# https://developers.tripo3d.ai/en/billing
# https://platform.tripo3d.ai/api-keys
# uv pip install --system --break-system-packages -U python-dotenv requests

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


# submitting low-poly image-to-3d job using tripo p-series
def meshFromPngTripo(
    pthImg:    Path,
    model:     str  = "P2-20260801",
    faceLimit: int  = 2000,
    isQuad:    bool = False,
) -> str:
    try:
        tok = uploadImage(pthImg)

        dctBody = {
            "input":           tok,
            "model":           model,       # P2-20260801 (low-poly/quad) or P1-20260311 (low-poly)
            "face_limit":      faceLimit,   # P2: 48..50000 tris (48..25000 if quad=True)
            "texture":         True,
            "pbr":             False,       # omitting glossy normal/metallic maps for stylized look
            "texture_quality": "standard",
        }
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
        print("meshFromPngTripo failed")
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
    pthImg:          Path,
    dirOut:          Path,
    faceLimit:       int              = 2000,
    doRig:           bool             = False,
    lstAnimPresets:  list[str] | None = None,
    inPlace:         bool             = True,
    tskMeshExisting: str              = "",
    tskRigExisting:  str              = "",
):
    try:
        dirOut.mkdir(parents=True, exist_ok=True)
        pthMeta = dirOut / "manifest.json"
        dctMeta = {}
        # preserving metadata when reusing existing manifest
        if pthMeta.exists():
            dctMeta = json.loads(pthMeta.read_text(encoding="utf-8"))

        if tskMeshExisting:
            # skipping mesh generation when reusing confirmed tripo task_id
            tskMesh = tskMeshExisting
            dctMeta["mesh_task_id"] = tskMesh
            print(f"reusing existing mesh task_id={tskMesh}")
        else:
            print("step 1: submitting tripo image-to-3d job")
            tskMesh = meshFromPngTripo(
                pthImg,
                model="P2-20260801",
                faceLimit=faceLimit,
                isQuad=False,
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

        if not doRig:
            print("stopping after mesh step (inspect glb before spending rigging credits)")
            return dctMeta

        if tskRigExisting:
            tskRig = tskRigExisting
            dctMeta["rig_task_id"] = tskRig
            print(f"reusing existing rig task_id={tskRig}")
        else:
            print("step 2: submitting rigging job")
            tskRig = rigCharacter(tskMesh, spec="tripo", outFormat="glb")
            dctRigData = pollTask(tskRig)
            lstRig     = downloadTaskOutput(dctRigData, dirOut / "rigged", stem="rigged_base")

            lstRigStr = []
            for idx1, pth in enumerate(lstRig):
                lstRigStr.append(str(pth))

            dctMeta["rig_task_id"] = tskRig
            dctMeta["rig_files"]   = lstRigStr
            pthMeta.write_text(json.dumps(dctMeta, indent=2), encoding="utf-8")

        if not lstAnimPresets:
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
    pthImg = Path("2d-stylized-faceted-low-poly--a-pose.png")
    dirOut = Path("out-2")

    # pass 1: generate and inspect raw low-poly mesh first (doRig=False)
    if False:
        runPipeline(
            pthImg=pthImg,
            dirOut=dirOut,
            faceLimit=2000,
            doRig=False,
            lstAnimPresets=None,
            tskMeshExisting="",
        )

    # pass 2: paste mesh_task_id from out/manifest.json and flip to True
    # biped presets (max 5 per call): 
    #   preset:idle, preset:walk, preset:run, preset:jump, preset:slash, preset:fall, preset:climb, preset:dive
    if True:
        runPipeline(
            pthImg=pthImg,
            dirOut=dirOut,
            doRig=True,
            lstAnimPresets=[
                "preset:idle",
                "preset:walk",
                "preset:run",
                "preset:jump",
            ],
            inPlace=True,
            tskMeshExisting="0f75e158-be98-4d13-b4ef-80cc23175351",
            tskRigExisting="",
        )