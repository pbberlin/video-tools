# https://developers.tripo3d.ai/en/billing
# https://platform.tripo3d.ai/api-keys
# uv pip install --system --break-system-packages -U python-dotenv requests

import hashlib
import json
import os
import sys
import time
from   pathlib  import Path
import requests
from   dotenv   import load_dotenv


def stackTrace(e):
    print(e)


load_dotenv(override=True)
TRIPO_KEY = os.getenv("TRIPO_KEY")
if not TRIPO_KEY:
    print("missing TRIPO_KEY in environment")
    sys.exit(-1)

HEADERS  = {"Authorization": f"Bearer {TRIPO_KEY}"}
BASE_URL = "https://openapi.tripo3d.ai/v3"


# normalizing single path or multiview dict and verifying files exist
def normalizeInputs(inpImages: Path | dict[str, Path | None]) -> dict[str, Path]:
    try:
        dctClean = {}
        if isinstance(inpImages, Path):
            if not inpImages.exists():
                raise FileNotFoundError(f"missing input image: {inpImages}")
            dctClean["front"] = inpImages
            return dctClean

        lstKeys = list(inpImages.keys())
        for idx1, kView in enumerate(lstKeys):
            pth = inpImages[kView]
            if pth is None:
                continue
            if not isinstance(pth, Path):
                pth = Path(pth)
            if not pth.exists():
                raise FileNotFoundError(f"missing input image for '{kView}': {pth}")
            dctClean[kView] = pth

        if len(dctClean) == 0:
            raise ValueError("no input images provided")

        if len(dctClean) >= 2 and "front" not in dctClean:
            raise ValueError("multiview requires 'front' plus at least one of 'left', 'right', 'back'")

        return dctClean
    except Exception as exc:
        stackTrace(exc)
        print("normalizeInputs failed")
        raise


# hashing image bytes and model so identical runs reuse output dir
def computeInputHash(dctViews: dict[str, Path], model: str) -> str:
    try:
        hasher  = hashlib.sha256()
        hasher.update(model.encode("utf-8"))
        lstKeys = sorted(dctViews.keys())
        for idx1, kView in enumerate(lstKeys):
            pth = dctViews[kView]
            hasher.update(kView.encode("utf-8"))
            hasher.update(pth.name.encode("utf-8"))
            hasher.update(pth.read_bytes())
        return hasher.hexdigest()[:6]
    except Exception as exc:
        stackTrace(exc)
        print("computeInputHash failed")
        raise


# reusing dir for matching input set or incrementing out-NN-model-hash
def resolveOutDir(
    dctViews:  dict[str, Path],
    model:     str,
    dirRoot:   Path = Path("."),
    strPrefix: str  = "out",
) -> tuple[Path, str]:
    try:
        strHash     = computeInputHash(dctViews, model)
        strModelTag = "v35" if model.startswith("v3.5") else "p2"
        maxIdx      = 0

        lstDirs = sorted(dirRoot.glob(f"{strPrefix}-*"))
        for idx1, pthDir in enumerate(lstDirs):
            if idx1 % 100 == 0 and idx1 > 0:
                print(f"\t{idx1:3} of {pthDir.name} of {dirRoot}")
            if not pthDir.is_dir():
                continue

            if pthDir.name.endswith(f"-{strHash}"):
                return pthDir, strHash

            pthManifest = pthDir / "manifest.json"
            if pthManifest.exists():
                try:
                    dctCheck = json.loads(pthManifest.read_text(encoding="utf-8"))
                    if dctCheck.get("input_hash") == strHash:
                        return pthDir, strHash
                except Exception as exc:
                    stackTrace(exc)
                    print(f"manifest read failed: {pthManifest}")

            lstParts = pthDir.name.split("-")
            if len(lstParts) >= 2 and lstParts[1].isdigit():
                idxNum = int(lstParts[1])
                if idxNum > maxIdx:
                    maxIdx = idxNum

        nextIdx = maxIdx + 1
        dirOut  = dirRoot / f"{strPrefix}-{nextIdx:02d}-{strModelTag}-{strHash}"
        return dirOut, strHash
    except Exception as exc:
        stackTrace(exc)
        print("resolveOutDir failed")
        raise


# checking existing glb or fbx artifact by stem
def findExistingStem(dirSub: Path, stem: str) -> Path | None:
    lstExts = [".glb", ".fbx"]
    for idx1, strExt in enumerate(lstExts):
        pth = dirSub / f"{stem}{strExt}"
        if pth.exists():
            return pth
    return None


# pausing before rigging so user can abort if mesh was not inspected
def warnBeforeRigging(pthMesh: Path, secDelay: int = 20) -> None:
    print("")
    print("=" * 72)
    print(f"WARNING: mesh already exists at {pthMesh}")
    print(f"rigging is NOW taking place in {secDelay} seconds.")
    print("have you inspected the previously generated model?")
    print("press Ctrl+C to abort before spending rigging credits.")
    print("=" * 72)
    lstSecs = list(range(secDelay, 0, -1))
    for idx1, secLeft in enumerate(lstSecs):
        print(f"\tstarting rig in {secLeft:2}s... (Ctrl+C to abort)", flush=True)
        time.sleep(1)


# uploading local image to obtain short-lived file_token
def uploadImage(pth: Path) -> str:
    try:
        strMime = "image/png"
        if pth.suffix.lower() in (".jpg", ".jpeg"):
            strMime = "image/jpeg"

        with pth.open("rb") as fh:
            rsp = requests.post(
                f"{BASE_URL}/files",
                headers=HEADERS,
                files={"file": (pth.name, fh, strMime)},
                timeout=120,
            )

        res = rsp.json()
        if res.get("code") != 0:
            raise RuntimeError(f"tripo upload error: {res}")

        tok = res["data"]["file_token"]
        print(f"\tuploaded {pth.name} -> {tok}")
        return tok
    except Exception as exc:
        stackTrace(exc)
        print("uploadImage failed")
        raise


# multiview low-poly job
#   front required + at least one of left/right/back
#   strictly aligned views
#
# Alternatively - use tripo model "v3.5-20261108"
#   - omit quad, 
#   - face_limit ≥ 20,000 or omit 
#   - later: retopologize everything but face in blender
def mesh_fromMulti(
  dctViewPaths: dict[str, Path],          # e.g. {"front": pthFront, "left": pthSide, "back": pthBack}
  model:        str        = "P2-20260801",
  faceLimit:    int | None = 6000,
  isQuad:       bool       = False,
) -> str:


  try:
    if "front" not in dctViewPaths or len(dctViewPaths) < 2:
      raise ValueError("multiview requires 'front' plus at least one of 'left', 'right', 'back'")

    lstInputs = []
    lstKeys   = list(dctViewPaths.keys())
    for idx1, kView in enumerate(lstKeys):
      pth = dctViewPaths[kView]
      tok = uploadImage(pth)
      lstInputs.append({kView: tok})

    dctBody = {
      "inputs":            lstInputs,
      "model":             model,
      "pbr":                False,           # omitting glossy normal/metallic maps for stylized look
      "texture":            True,
      "texture_quality":   "detailed",       # 4K so the face UV patch stays sharp
      "texture_alignment": "original_image", # prioritize 2D reference colors/features
      "delight":            False,           # keep stylized shading from 2D art
    }
    # omitting face_limit when None (required for v3.5 default)
    if faceLimit is not None:
      dctBody["face_limit"] = faceLimit
    if model == "P2-20260801" and isQuad:
      dctBody["quad"] = True

    print(f" requesting from {BASE_URL}/generation/multiview-to-model")
    rsp = requests.post(
      f"{BASE_URL}/generation/multiview-to-model",
      headers={**HEADERS, "Content-Type": "application/json"},
      json=dctBody,
      timeout=120,
    )
    res = rsp.json()
    if res.get("code") != 0:
      raise RuntimeError(f"tripo multiview-to-model error: {res}")

    return res["data"]["task_id"]
  except Exception as exc:
    stackTrace(exc)
    print("mesh_fromMulti failed")
    raise



# single a-pose front impage input
def mesh_fromSingleImg(
    pthImg:    Path,
    model:     str        = "P2-20260801",
    faceLimit: int | None = 2000,
    isQuad:    bool       = False,
) -> str:
    try:
        tok = uploadImage(pthImg)

        dctBody = {
            "input":              tok,
            "model":              model,       # P2-20260801 (low-poly/quad) or P1-20260311 (low-poly)
            "pbr":                False,       # omitting glossy normal/metallic maps for stylized look
            "texture":            True,
            "texture_quality":   "detailed",       # 4K so the face UV patch stays sharp
            "texture_alignment": "original_image", # prioritize 2D reference colors/features
            "delight":            False,           # keep stylized shading from 2D art
        }
        # P2: 48..50000 tris (48..25000 if quad=True); v3.5: >=20000 or omit
        if faceLimit is not None:
            dctBody["face_limit"] = faceLimit
        # enabling quad forces fbx output; keep False for direct glb
        if model == "P2-20260801" and isQuad:
            dctBody["quad"] = True

        print(f" requesting from {BASE_URL}/generation/image-to-model")
        rsp = requests.post(
            f"{BASE_URL}/generation/image-to-model",
            headers={**HEADERS, "Content-Type": "application/json"},
            json=dctBody,
            timeout=120,
        )
        res = rsp.json()
        if res.get("code") != 0:
            raise RuntimeError(f"tripo image-to-model error: {res}")

        tskId = res["data"]["task_id"]
        return tskId
    except Exception as exc:
        stackTrace(exc)
        print("mesh_fromSingleImg failed")
        raise



# polling async task until completion
def pollTask(tskId: str, secWait: int = 3, cntMax: int = 200) -> dict:
    try:
        for idx1 in range(cntMax):
            rsp = requests.get(
                f"{BASE_URL}/tasks/{tskId}",
                headers=HEADERS,
                timeout=30,
            )
            res = rsp.json()
            if res.get("code") != 0:
                raise RuntimeError(f"tripo status error: {res}")

            dctData = res.get("data", {})
            st      = dctData.get("status", "unknown")
            prog    = dctData.get("progress", 0)
            print(f"\tpoll {idx1:3}: status={st} progress={prog}%")

            if st == "success":
                credits = dctData.get("credits_consumed")
                if credits is not None:
                    print(f"\ttask done, credits_consumed={credits}")
                return dctData

            if st in ("failed", "cancelled", "banned", "expired"):
                raise RuntimeError(f"tripo task {tskId} ended with status={st}: {dctData}")

            time.sleep(secWait)

        raise TimeoutError(f"polling timed out for {tskId}")
    except Exception as exc:
        stackTrace(exc)
        print("pollTask failed")
        raise


# downloading expiring signed output urls locally
def downloadTaskOutput(dctTaskData: dict, dirOut: Path, stem: str) -> list[Path]:
    try:
        dirOut.mkdir(parents=True, exist_ok=True)
        dctOut   = dctTaskData.get("output", {})
        lstSaved = []

        urlModel = (
            dctOut.get("model_url")
            or dctOut.get("pbr_model")
            or dctOut.get("model")
        )
        if urlModel:
            strExt = ".glb"
            strLow = urlModel.split("?")[0].lower()
            if strLow.endswith(".fbx"):
                strExt = ".fbx"

            pth = dirOut / f"{stem}{strExt}"
            binRsp = requests.get(urlModel, timeout=180)
            binRsp.raise_for_status()
            pth.write_bytes(binRsp.content)
            lstSaved.append(pth)
            print(f"\tsaved {pth}")

        urlPrev = dctOut.get("rendered_image_url")
        if urlPrev:
            pthPrev = dirOut / f"{stem}_preview.webp"
            binPrev = requests.get(urlPrev, timeout=60)
            binPrev.raise_for_status()
            pthPrev.write_bytes(binPrev.content)
            lstSaved.append(pthPrev)
            print(f"\tsaved {pthPrev}")

        return lstSaved
    except Exception as exc:
        stackTrace(exc)
        print("downloadTaskOutput failed")
        raise


# step 2: inserting humanoid skeleton via tripo auto-rig
def rigCharacter(
    tskMeshId: str,
    spec:      str = "tripo",
    outFormat: str = "glb",
) -> str:
    try:
        dctBody = {
            "input":      tskMeshId,
            "model":      "v3.0-20260909", # recommended humanoid rig model
            "rig_type":   "biped",
            "spec":       spec,            # tripo | mixamo | unity | unreal | vrm
            "out_format": outFormat,
        }

        rsp = requests.post(
            f"{BASE_URL}/animations/rig",
            headers={**HEADERS, "Content-Type": "application/json"},
            json=dctBody,
            timeout=120,
        )
        res = rsp.json()
        if res.get("code") != 0:
            raise RuntimeError(f"tripo rig submit error: {res}")

        tskRigId = res["data"]["task_id"]
        print(f"\trig submitted, task_id={tskRigId}")
        return tskRigId
    except Exception as exc:
        stackTrace(exc)
        print("rigCharacter failed")
        raise


# step 3: applying 1..5 preset animations onto rigged task
def retargetAnimations(
    tskRigId:       str,
    lstAnimPresets: list[str],
    outFormat:      str  = "glb",
    inPlace:        bool = True,
) -> str:
    try:
        if len(lstAnimPresets) > 5:
            raise ValueError("tripo retarget accepts max 5 presets per request")

        dctBody = {
            "input":            tskRigId,
            "out_format":       outFormat,
            "animate_in_place": inPlace,
        }
        # api requires animation (single) or animations (list), mutually exclusive
        if len(lstAnimPresets) == 1:
            dctBody["animation"] = lstAnimPresets[0]
        else:
            dctBody["animations"] = lstAnimPresets

        rsp = requests.post(
            f"{BASE_URL}/animations/retarget",
            headers={**HEADERS, "Content-Type": "application/json"},
            json=dctBody,
            timeout=120,
        )
        res = rsp.json()
        if res.get("code") != 0:
            raise RuntimeError(f"tripo retarget submit error: {res}")

        tskAnimId = res["data"]["task_id"]
        print(f"\tretarget submitted, task_id={tskAnimId}")
        return tskAnimId
    except Exception as exc:
        stackTrace(exc)
        print("retargetAnimations failed")
        raise


def runPipeline(
    inpImages:       Path | dict[str, Path | None],
    dirOut:          Path | None      = None,
    useV35:          bool             = False,
    faceLimit:       int | None       = None,
    isQuad:          bool             = False,
    lstAnimPresets:  list[str] | None = None,
    inPlace:         bool             = True,
    secRigWarning:   int              = 20,
):
    try:
        dctViews = normalizeInputs(inpImages)
        isMulti  = len(dctViews) > 1

        # selecting model and validating model-specific limits
        if useV35:
            strModel  = "v3.5-20261108"
            isQuadUse = False
            if faceLimit is not None and faceLimit < 20000:
                raise ValueError("v3.5-20261108 requires faceLimit >= 20000 or None")
            faceLimitUse = faceLimit
        else:
            strModel  = "P2-20260801"
            isQuadUse = isQuad
            if faceLimit is None:
                faceLimitUse = 6000 if isMulti else 2000
            else:
                faceLimitUse = faceLimit

        if dirOut is None:
            dirOut, strHash = resolveOutDir(dctViews, strModel)
        else:
            strHash = computeInputHash(dctViews, strModel)

        print(f"output directory: {dirOut} (model={strModel}, multi={isMulti})")
        dirOut.mkdir(parents=True, exist_ok=True)
        pthMeta = dirOut / "manifest.json"
        dctMeta = {}
        # preserving metadata when reusing existing manifest
        if pthMeta.exists():
            dctMeta = json.loads(pthMeta.read_text(encoding="utf-8"))

        dctInputsStr = {}
        lstViewKeys  = list(dctViews.keys())
        for idx1, kView in enumerate(lstViewKeys):
            dctInputsStr[kView] = str(dctViews[kView])

        dctMeta["input_hash"]  = strHash
        dctMeta["model"]       = strModel
        dctMeta["mode"]        = "multiview" if isMulti else "single"
        dctMeta["input_files"] = dctInputsStr

        pthMesh = findExistingStem(dirOut / "mesh", "mesh_lowpoly")
        tskMesh = dctMeta.get("mesh_task_id", "")

        if pthMesh is not None and not tskMesh:
            raise RuntimeError(f"mesh exists at {pthMesh} but mesh_task_id missing in {pthMeta}")

        if pthMesh is None:
            if isMulti:
                print(f"step 1: submitting tripo multiview-to-model job ({strModel})")
                tskMesh = mesh_fromMulti(
                    dctViews,
                    model=strModel,
                    faceLimit=faceLimitUse,
                    isQuad=isQuadUse,
                )
            else:
                pthSingle = dctViews[lstViewKeys[0]]
                print(f"step 1: submitting tripo image-to-model job ({strModel})")
                tskMesh = mesh_fromSingleImg(
                    pthSingle,
                    model=strModel,
                    faceLimit=faceLimitUse,
                    isQuad=isQuadUse,
                )
            print(f"\tmesh task_id={tskMesh}")

            dctMeshData = pollTask(tskMesh)
            lstMesh     = downloadTaskOutput(dctMeshData, dirOut / "mesh", stem="mesh_lowpoly")

            lstMeshStr = []
            for idx1, pth in enumerate(lstMesh):
                lstMeshStr.append(str(pth))

            dctMeta["mesh_task_id"] = tskMesh
            dctMeta["mesh_files"]   = lstMeshStr
            # saving task_id immediately so rigging can retry without regenerating mesh
            pthMeta.write_text(json.dumps(dctMeta, indent=2), encoding="utf-8")
            print("stopping after mesh step (inspect glb, then re-run script to rig)")
            return dctMeta

        print(f"reusing existing mesh: {pthMesh} (task_id={tskMesh})")

        pthRig = findExistingStem(dirOut / "rigged", "rigged_base")
        tskRig = dctMeta.get("rig_task_id", "")

        if pthRig is not None and not tskRig:
            raise RuntimeError(f"rig exists at {pthRig} but rig_task_id missing in {pthMeta}")

        if pthRig is None:
            warnBeforeRigging(pthMesh, secDelay=secRigWarning)
            print("step 2: submitting rigging job")
            tskRig     = rigCharacter(tskMesh, spec="tripo", outFormat="glb")
            dctRigData = pollTask(tskRig)
            lstRig     = downloadTaskOutput(dctRigData, dirOut / "rigged", stem="rigged_base")

            lstRigStr = []
            for idx1, pth in enumerate(lstRig):
                lstRigStr.append(str(pth))

            dctMeta["rig_task_id"] = tskRig
            dctMeta["rig_files"]   = lstRigStr
            pthMeta.write_text(json.dumps(dctMeta, indent=2), encoding="utf-8")
        else:
            print(f"reusing existing rig: {pthRig} (task_id={tskRig})")

        if not lstAnimPresets:
            return dctMeta

        pthAnim = findExistingStem(dirOut / "rigged", "rigged_animated")
        if pthAnim is not None:
            print(f"animated output already exists: {pthAnim}")
            return dctMeta

        print("step 3: submitting animation retarget job")
        tskAnim     = retargetAnimations(tskRig, lstAnimPresets, outFormat="glb", inPlace=inPlace)
        dctAnimData = pollTask(tskAnim)
        lstAnim     = downloadTaskOutput(dctAnimData, dirOut / "rigged", stem="rigged_animated")

        lstAnimStr = []
        for idx1, pth in enumerate(lstAnim):
            lstAnimStr.append(str(pth))

        dctMeta["anim_task_id"] = tskAnim
        dctMeta["anim_files"]   = lstAnimStr
        pthMeta.write_text(json.dumps(dctMeta, indent=2), encoding="utf-8")
        return dctMeta
    except Exception as exc:
        stackTrace(exc)
        print("runPipeline failed")
        raise


if __name__ == "__main__":
    # single-image input: provide Path or 1-key dict
    # multi-image input:  provide dict with "front" + at least one of "left", "right", "back"
    #                     (set unused views to None or comment them out)


    if False:
        inpImages = {
            "front": Path("frontal-view--stylized-faceted-low-poly.png"),
            "left":  Path("left-view--stylized-faceted-low-poly.png"),
            "back":  Path("back-view--stylized-faceted-low-poly.png"),
        }

    inpImages = {
        "front": Path("aligned_for_tripo/front_aligned.png"),
        "left":  Path("aligned_for_tripo/left_aligned.png"),
        "back":  Path("aligned_for_tripo/back_aligned.png"),
    }

    # False -> P2-20260801   (faceLimit defaults: 2000 single / 6000 multi)
    # True  -> v3.5-20261108 (omits quad; faceLimit None or >= 20000)
    useV35 = False

    # biped presets (max 5 per call): 
    #   preset:idle, preset:walk, preset:run, preset:jump, preset:slash, preset:fall, preset:climb, preset:dive
    runPipeline(
        inpImages=inpImages,
        dirOut=None,           # auto-resolved as out-NN-{p2|v35}-{hash6}
        useV35=useV35,
        faceLimit=None,
        isQuad=False,
        lstAnimPresets=[
            "preset:idle",
            "preset:walk",
            "preset:run",
            "preset:jump",
        ],
        inPlace=True,
        secRigWarning=20,
    )