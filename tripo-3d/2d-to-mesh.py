# https://developers.tripo3d.ai/en/billing
# https://developers.tripo3d.ai/en/usage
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


# hashing image bytes, model, quad mode, and faceLimit so matching runs reuse output dir
def computeInputHash(
    dctViews:  dict[str, Path],
    model:     str,
    isQuad:    bool,
    faceLimit: int | None,
) -> str:
    try:
        hasher  = hashlib.sha256()
        strCfg  = f"{model}|quad={isQuad}|faces={faceLimit}"
        hasher.update(strCfg.encode("utf-8"))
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
    isQuad:    bool,
    faceLimit: int | None,
    dirRoot:   Path = Path("."),
    strPrefix: str  = "out",
) -> tuple[Path, str]:
    try:
        strHash     = computeInputHash(dctViews, model, isQuad, faceLimit)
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


# checking existing fbx or glb artifact by stem (preferring expected format first)
def findExistingStem(dirSub: Path, stem: str, preferFormat: str = "glb") -> Path | None:
    if preferFormat == "fbx":
        lstExts = [".fbx", ".glb"]
    else:
        lstExts = [".glb", ".fbx"]

    for idx1, strExt in enumerate(lstExts):
        pth = dirSub / f"{stem}{strExt}"
        if pth.exists():
            return pth
    return None


# pausing before rigging so user can abort if mesh was not inspected
def warnBeforeRigging(pthMesh: Path, secDelay: int = 120) -> None:
    print("")
    print("=" * 72)
    print(f"WARNING: local mesh ready at {pthMesh}")
    print(f"rigging is NOW taking place in {secDelay} seconds.")
    print("have you inspected / edited the model?")
    print("=" * 72)
    lstSecs = list(range(secDelay, 0, -2))
    for idx1, secLeft in enumerate(lstSecs):
        print(f"\tstarting rig in {secLeft:2}s... (Ctrl+C to abort)", flush=True)
        time.sleep(1)


# uploading local image or 3d model (.glb/.fbx/.obj) to obtain short-lived file_token
def uploadFile(pth: Path) -> str:
    try:
        if not pth.exists():
            raise FileNotFoundError(f"missing file for upload: {pth}")

        extLow   = pth.suffix.lower()
        dctMimes = {
            ".png":  "image/png",
            ".jpg":  "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".glb":  "model/gltf-binary",
            ".gltf": "model/gltf+json",
            ".fbx":  "application/octet-stream",
            ".obj":  "application/octet-stream",
            ".stl":  "application/octet-stream",
        }
        strMime = dctMimes.get(extLow, "application/octet-stream")

        with pth.open("rb") as fh:
            rsp = requests.post(
                f"{BASE_URL}/files",
                headers=HEADERS,
                files={"file": (pth.name, fh, strMime)},
                timeout=180,
            )

        res = rsp.json()
        if res.get("code") != 0:
            raise RuntimeError(f"tripo upload error: {res}")

        tok = res["data"]["file_token"]
        print(f"\tuploaded {pth.name:28s} -> {tok}")
        return tok
    except Exception as exc:
        stackTrace(exc)
        print("uploadFile failed")
        raise


# backward-compatible alias
uploadImage = uploadFile


# importing local 3d model as task_id (needed only if retargeting a local rigged file without task_id)
def importModel(pthModel: Path) -> str:
    try:
        tok = uploadFile(pthModel)
        rsp = requests.post(
            f"{BASE_URL}/models/import",
            headers={**HEADERS, "Content-Type": "application/json"},
            json={"input": tok},
            timeout=120,
        )
        res = rsp.json()
        if res.get("code") != 0:
            raise RuntimeError(f"tripo model import error: {res}")

        tskImp = res["data"]["task_id"]
        print(f"\timport submitted, task_id={tskImp}")
        pollTask(tskImp)
        return tskImp
    except Exception as exc:
        stackTrace(exc)
        print("importModel failed")
        raise


# multiview low-poly job
def mesh_fromMulti(
    dctViewPaths: dict[str, Path],
    model:        str        = "P2-20260801",
    faceLimit:    int | None = 3500,
    isQuad:       bool       = False,
) -> str:
    try:
        if "front" not in dctViewPaths or len(dctViewPaths) < 2:
            raise ValueError("multiview requires 'front' plus at least one of 'left', 'right', 'back'")

        lstInputs = []
        lstKeys   = list(dctViewPaths.keys())
        for idx1, kView in enumerate(lstKeys):
            pth = dctViewPaths[kView]
            tok = uploadFile(pth)
            lstInputs.append({kView: tok})

        dctBody = {
            "inputs":            lstInputs,
            "model":             model,
            "pbr":               False,            # omitting glossy normal/metallic maps for stylized look
            "texture":           True,
            "texture_quality":   "detailed",       # 4K so the face UV patch stays sharp
            "texture_alignment": "original_image", # prioritize 2D reference colors/features
            "delight":           False,            # keep stylized shading from 2D art
        }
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


# single a-pose front image input
def mesh_fromSingleImg(
    pthImg:    Path,
    model:     str        = "P2-20260801",
    faceLimit: int | None = 3500,
    isQuad:    bool       = False,
) -> str:
    try:
        tok = uploadFile(pthImg)

        dctBody = {
            "input":             tok,
            "model":             model,
            "pbr":               False,
            "texture":           True,
            "texture_quality":   "detailed",
            "texture_alignment": "original_image",
            "delight":           False,
        }
        if faceLimit is not None:
            dctBody["face_limit"] = faceLimit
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

        return res["data"]["task_id"]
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
            print(f"\tpoll {idx1:3}: status={st} progress={int(prog):-2d}%")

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

            pth    = dirOut / f"{stem}{strExt}"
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


# step 2: inserting humanoid skeleton via tripo auto-rig (accepts file_token or Path)
def rigCharacter(
    inpModel:  str | Path,
    spec:      str = "tripo",
    outFormat: str = "glb",
) -> str:
    try:
        if isinstance(inpModel, Path):
            tokModel = uploadFile(inpModel)
        else:
            tokModel = inpModel

        dctBody = {
            "input":      tokModel,
            "model":      "v3.0-20260909", # recommended humanoid rig model
            "rig_type":   "biped",
            "spec":       spec,            # tripo | mixamo | unity | unreal | vrm
            "out_format": outFormat,       # "fbx" when quad=True else "glb"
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
        print(f"\trig submitted (out_format={outFormat}), task_id={tskRigId}")
        return tskRigId
    except Exception as exc:
        stackTrace(exc)
        print("rigCharacter failed")
        raise


# step 3: applying 1..5 preset animations onto rigged task_id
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
        print(f"\tretarget submitted (out_format={outFormat}), task_id={tskAnimId}")
        return tskAnimId
    except Exception as exc:
        stackTrace(exc)
        print("retargetAnimations failed")
        raise


def runPipeline(
    inpImages:      Path | dict[str, Path | None],
    dirOut:         Path | None      = None,
    pthCustomMesh:  Path | None      = None, # optional Blender-edited .fbx/.glb override
    useV35:         bool             = False,
    faceLimit:      int | None       = None,
    isQuad:         bool             = False,
    lstAnimPresets: list[str] | None = None,
    inPlace:        bool             = True,
    secRigWarning:  int              = 20,
):
    try:
        dctViews = normalizeInputs(inpImages)
        isMulti  = len(dctViews) > 1

        if useV35:
            strModel     = "v3.5-20261108"
            isQuadUse    = False
            if faceLimit is not None and faceLimit < 20000:
                raise ValueError("v3.5-20261108 requires faceLimit >= 20000 or None")
            faceLimitUse = faceLimit
        else:
            strModel     = "P2-20260801"
            isQuadUse    = isQuad
            if faceLimit is None:
                faceLimitUse = 3500
            else:
                faceLimitUse = faceLimit

        # output format tied directly to quad mode
        strOutFormat = "fbx" if isQuadUse else "glb"

        if dirOut is None:
            dirOut, strHash = resolveOutDir(dctViews, strModel, isQuadUse, faceLimitUse)
        else:
            strHash = computeInputHash(dctViews, strModel, isQuadUse, faceLimitUse)

        print(f"output directory: {dirOut} (model={strModel}, multi={isMulti}, quad={isQuadUse}, fmt={strOutFormat})")
        dirOut.mkdir(parents=True, exist_ok=True)
        pthMeta = dirOut / "manifest.json"
        dctMeta = {}
        if pthMeta.exists():
            dctMeta = json.loads(pthMeta.read_text(encoding="utf-8"))

        dctInputsStr = {}
        lstViewKeys  = list(dctViews.keys())
        for idx1, kView in enumerate(lstViewKeys):
            dctInputsStr[kView] = str(dctViews[kView])

        dctMeta["input_hash"]  = strHash
        dctMeta["model"]       = strModel
        dctMeta["quad"]        = isQuadUse
        dctMeta["face_limit"]  = faceLimitUse
        dctMeta["out_format"]  = strOutFormat
        dctMeta["mode"]        = "multiview" if isMulti else "single"
        dctMeta["input_files"] = dctInputsStr

        # resolving local mesh: explicit custom mesh override or generated mesh_lowpoly
        if pthCustomMesh is not None:
            if not pthCustomMesh.exists():
                raise FileNotFoundError(f"missing pthCustomMesh: {pthCustomMesh}")
            pthMesh = pthCustomMesh
        else:
            pthMesh = findExistingStem(dirOut / "mesh", "mesh_lowpoly", preferFormat=strOutFormat)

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
            pthMeta.write_text(json.dumps(dctMeta, indent=2), encoding="utf-8")
            print(f"stopping after mesh step (inspect/edit {strOutFormat} in Blender, then re-run to rig)")
            return dctMeta

        print(f"using local mesh file: {pthMesh}")

        pthRig = findExistingStem(dirOut / "rigged", "rigged_base", preferFormat=strOutFormat)
        tskRig = dctMeta.get("rig_task_id", "")

        if pthRig is None:
            warnBeforeRigging(pthMesh, secDelay=secRigWarning)
            print("step 2: uploading local mesh and submitting rigging job")
            tokMesh    = uploadFile(pthMesh)
            tskRig     = rigCharacter(tokMesh, spec="tripo", outFormat=strOutFormat)
            dctRigData = pollTask(tskRig)
            lstRig     = downloadTaskOutput(dctRigData, dirOut / "rigged", stem="rigged_base")

            lstRigStr = []
            for idx1, pth in enumerate(lstRig):
                lstRigStr.append(str(pth))

            dctMeta["rigged_from_file"] = str(pthMesh)
            dctMeta["rig_task_id"]      = tskRig
            dctMeta["rig_files"]        = lstRigStr
            pthMeta.write_text(json.dumps(dctMeta, indent=2), encoding="utf-8")
        else:
            print(f"reusing existing rig: {pthRig}")
            # retarget endpoint requires a task_id; re-importing local rig if task_id missing
            if not tskRig and lstAnimPresets:
                print("rig_task_id missing; importing local rigged file to obtain fresh task_id")
                tskRig = importModel(pthRig)
                dctMeta["rig_task_id"] = tskRig
                pthMeta.write_text(json.dumps(dctMeta, indent=2), encoding="utf-8")

        if not lstAnimPresets:
            return dctMeta

        pthAnim = findExistingStem(dirOut / "rigged", "rigged_animated", preferFormat=strOutFormat)
        if pthAnim is not None:
            print(f"animated output already exists: {pthAnim}")
            return dctMeta

        print("step 3: submitting animation retarget job")
        tskAnim     = retargetAnimations(tskRig, lstAnimPresets, outFormat=strOutFormat, inPlace=inPlace)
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
    inpImages = {
        "front": Path("character-01/aligned/front_aligned.png"),
        "left":  Path("character-01/aligned/left_aligned.png"),
        "back":  Path("character-01/aligned/back_aligned.png"),
    }

    useV35 = False

    runPipeline(
        inpImages=inpImages,
        dirOut=None,           # auto-resolved as out-NN-{p2|v35}-{hash6}
        pthCustomMesh=None,    # optional: Path("custom_faceted.fbx") after Blender edits
        useV35=useV35,
        # faceLimit=3500,
        faceLimit=2500,
        isQuad=True,           # forces fbx across mesh, rig, and retarget steps
        lstAnimPresets=[
            "preset:idle",
            "preset:walk",
            "preset:run",
            "preset:jump",
        ],
        inPlace=True,
        secRigWarning=120,
    )