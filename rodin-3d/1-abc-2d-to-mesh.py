# https://hyper3d.ai/workspace/rodin
# uv pip install --system --break-system-packages -U python-dotenv

import json
import os
import sys
import time
from   pathlib  import Path
import requests
from   dotenv   import load_dotenv, dotenv_values 
import subprocess


def stackTrace(e):
    print(e)

load_dotenv(override=True) 
# print(f"key is {os.getenv('RODIN_KEY')}")
RODIN_KEY = os.getenv("RODIN_KEY")
if not RODIN_KEY:
    print("missing RODIN_KEY in environment")
    sys.exit(-1)

HEADERS = {"Authorization": f"Bearer {RODIN_KEY}"}
BASE_URL = "https://api.hyper3d.com/api/v2"

# sys.exit(-1)




def meshFromPng1(lstPthImg: list[Path], prompt: str):
    lstFiles = []
    lstHandles = []
    try:
        for pth in lstPthImg:
            fh = pth.open("rb")
            lstHandles.append(fh)
            lstFiles.append(("images", (pth.name, fh, "image/png")))

        dataBestLow = {
            "prompt":               prompt,
            "tier":                 "Gen-2.5-Medium", # faithful sculpt; allows <20K tris (High floors at 20K)
            "condition_mode":       "concat",         # explicit multi-view of same character
            "mesh_mode":            "Raw",            # irregular faceted triangles, NOT smooth rectangular Quads
            "quality_override":     "1800",           # try 1200..2500 for bold stylized facets (min 500)
            "geometry_file_format": "glb",
            "material":             "Shaded",         # keeps stylized look instead of glossy PBR
            "texture_delight":      "false",          # DO NOT strip painted eyes/lips/plane shading
            "TAPose":               "true",
        }

        rsp = requests.post(
            f"{BASE_URL}/rodin",
            headers=HEADERS,
            files=lstFiles,
            data=dataBestLow,
            timeout=120,
        )
        job = rsp.json()
        if job.get("error"):
            raise RuntimeError(f"rodin submit error: {job}")

        return job["uuid"], job["jobs"]["subscription_key"]
    finally:
        for fh in lstHandles:
            fh.close()


# submitting 1-step smart low-poly job directly to polygen endpoint
def meshFromPngPolygen(
    lstPthImg: list[Path],
    prompt:    str,
    faceCount: int = 1800,
    meshMode:  str = "Quad",
):
    lstFiles   = []
    lstHandles = []
    try:
        for idx1, pth in enumerate(lstPthImg):
            fh = pth.open("rb")
            lstHandles.append(fh)
            lstFiles.append(("images", (pth.name, fh, "image/png")))

        dctData = {
            "prompt":               prompt,
            "face_count":           str(faceCount), # 200..10000 smart low-poly budget
            "mesh_mode":            meshMode,       # Quad for clean joint loops; Raw for tris
            "geometry_file_format": "glb",
            "material":             "Shaded",       # polygen defaults to None (untextured) if omitted
            "texture_mode":         "medium",
            "resolution":           "Basic",
        }

        print(f" requesting from {BASE_URL}/polygen")
        # return "xxxx", "yyyy"
     
        rsp = requests.post(
            f"{BASE_URL}/polygen",
            headers=HEADERS,
            files=lstFiles,
            data=dctData,
            timeout=120,
        )
        job = rsp.json()
        if job.get("error"):
            raise RuntimeError(f"polygen submit error: {job}")

        print(f"\tpolygen submitted, consumed={job.get('consumed')}")
        return job["uuid"], job["jobs"]["subscription_key"]
    except Exception as exc:
        stackTrace(exc)
        print("meshFromPngPolygen failed")
        raise
    finally:
        for idx1, fh in enumerate(lstHandles):
            fh.close()




# polling async task until all sub-jobs complete
def pollTask(subKey: str, secWait: int = 5, cntMax: int = 120):
    try:
        for idx1 in range(cntMax):
            rsp = requests.post(
                f"{BASE_URL}/status",
                headers={**HEADERS, "Content-Type": "application/json"},
                json={"subscription_key": subKey},
                timeout=30
            )
            res = rsp.json()
            if res.get("error"):
                raise RuntimeError(f"status error: {res}")

            lstJobs = res.get("jobs", [])
            lstStates = []
            for idx2, jobItem in enumerate(lstJobs):
                lstStates.append(jobItem.get("status", "Unknown"))

            print(f"\tpoll {idx1:3}: {', '.join(lstStates)}")

            isAllDone = len(lstStates) > 0
            for idx2, st in enumerate(lstStates):
                if st in ("Failed", "Canceled"):
                    raise RuntimeError(f"task failed with states: {lstStates}")
                if st != "Done":
                    isAllDone = False

            if isAllDone:
                return True

            time.sleep(secWait)

        raise TimeoutError(f"polling timed out for {subKey}")
    except Exception as exc:
        stackTrace(exc)
        print("pollTask failed")
        raise


# fetching expiring asset urls and writing locally
def downloadTask(tskUuid: str, dirOut: Path):
    try:
        dirOut.mkdir(parents=True, exist_ok=True)
        rsp = requests.post(
            f"{BASE_URL}/download",
            headers={**HEADERS, "Content-Type": "application/json"},
            json={"task_uuid": tskUuid},
            timeout=30
        )
        res = rsp.json()
        if res.get("error"):
            raise RuntimeError(f"download error: {res}")

        lstSaved = []
        lstItems = res.get("list", [])
        for idx1, item in enumerate(lstItems):
            pth = dirOut / item["name"]
            binRsp = requests.get(item["url"], timeout=120)
            binRsp.raise_for_status()
            pth.write_bytes(binRsp.content)
            lstSaved.append(pth)
            print(f"\tsaved {pth}")

        return lstSaved
    except Exception as exc:
        stackTrace(exc)
        print("downloadTask failed")
        raise


# querying animation catalog for permanent animation_id values
def listAnimations(category: str = "human"):
    try:
        dctParams = {}
        if category:
            dctParams["category"] = category

        rsp = requests.get(
            f"{BASE_URL}/rigging_animations",
            headers=HEADERS,
            params=dctParams,
            timeout=30
        )
        rsp.raise_for_status()
        lstAnims = rsp.json()

        for idx1, anim in enumerate(lstAnims):
            animId   = anim.get("animation_id", "")
            dispName = anim.get("display_name", "")
            desc     = anim.get("content_description", "")
            loopKind = anim.get("loop", {}).get("kind", "")
            dur      = anim.get("duration_seconds", 0.0)
            print(f"{animId:14} | {dispName:22} | {loopKind:8} | {dur:4.1f}s | {desc}")

        return lstAnims
    except Exception as exc:
        stackTrace(exc)
        print("listAnimations failed")
        raise


# step 2: insert bones   (Hyper3D Rigging API)
def rigCharacter(
    assetId:        str,
    lstAnimPresets: list[str] | None = None,
    inPlace:        bool             = True
):
    try:
        # matching standard humanoid proportions instead of caricature custom rig
        payload = {
            "asset_id":             assetId,
            "bone_template":        "human",
            "skinning_method":      "core",
            "geometry_file_format": "glb"
        }
        # "bone_template":        "custom",
        # "skeleton_description": (
        #     "stylized caricature character with an oversized head, "
        #     "neck joint, jaw joint, stubby short arms, tiny torso, and short legs"
        # ),

        # forcing multipart/form-data encoding without binary file attachment
        lstParts = []
        for idx1, tpl in enumerate(payload.items()):
            strKey, strVal = tpl
            lstParts.append((strKey, (None, strVal)))

        # repeating multipart field to bundle up to 10 animation clips in one job
        if lstAnimPresets:
            for idx1, animId in enumerate(lstAnimPresets):
                lstParts.append(("animation_preset", (None, animId)))
            if inPlace:
                lstParts.append(("in_place", (None, "true")))

        rsp = requests.post(
            f"{BASE_URL}/rigging",
            headers=HEADERS,
            files=lstParts,
            timeout=120
        )
        job = rsp.json()
        if job.get("error"):
            raise RuntimeError(f"rigging submit error: {job}")

        print(f"\trigging submitted, consumed={job.get('consumed')}")
        tskUuid = job["uuid"]
        subKey  = job["jobs"]["subscription_key"]
        return tskUuid, subKey
    except Exception as exc:
        stackTrace(exc)
        print("rigCharacter failed")
        raise



def runPipeline(
    lstPthImg:       list[Path],
    prompt:          str,
    dirOut:          Path,
    doRig:           bool             = False,
    lstAnimPresets:  list[str] | None = None,
    inPlace:         bool             = True,
    assetIdExisting: str              = ""
):
    try:
        dirOut.mkdir(parents=True, exist_ok=True)
        pthMeta = dirOut / "manifest.json"
        dctMeta = {}
        # preserving mesh_files metadata when reusing existing manifest
        if pthMeta.exists():
            dctMeta = json.loads(pthMeta.read_text(encoding="utf-8"))

        if assetIdExisting:
            # skipping mesh generation when reusing confirmed rodin asset
            tskMesh = assetIdExisting
            dctMeta["mesh_uuid"] = tskMesh
            print(f"reusing existing mesh asset_id={tskMesh}")
        else:
            print("step 1: submitting image-to-3d job")
            tskMesh, subMesh = meshFromPng1(lstPthImg, prompt)

            # tskMesh, subMesh = meshFromPngPolygen(
            #     lstPthImg,
            #     prompt,
            #     faceCount=1800,
            #     meshMode="Quad",
            # )


            print(f"\tmesh uuid={tskMesh}")

            pollTask(subMesh)
            lstMesh = downloadTask(tskMesh, dirOut / "mesh")

            lstMeshStr = []
            for idx1, pth in enumerate(lstMesh):
                lstMeshStr.append(str(pth))

            dctMeta["mesh_uuid"]  = tskMesh
            dctMeta["mesh_files"] = lstMeshStr
            # saving uuid immediately so rigging can retry without regenerating mesh
            pthMeta.write_text(json.dumps(dctMeta, indent=2), encoding="utf-8")

        if not doRig:
            print("stopping after mesh step (inspect glb before spending rigging credits)")
            return dctMeta

        print("step 2: submitting rigging job")
        tskRig, subRig = rigCharacter(
            tskMesh,
            lstAnimPresets=lstAnimPresets,
            inPlace=inPlace
        )
        print(f"\trig uuid={tskRig}")

        pollTask(subRig)
        lstRig = downloadTask(tskRig, dirOut / "rigged")

        lstRigStr = []
        for idx1, pth in enumerate(lstRig):
            lstRigStr.append(str(pth))

        dctMeta["rig_uuid"]  = tskRig
        dctMeta["rig_files"] = lstRigStr
        pthMeta.write_text(json.dumps(dctMeta, indent=2), encoding="utf-8")
        return dctMeta
    except Exception as exc:
        stackTrace(exc)
        print("runPipeline failed")
        raise


if __name__ == "__main__":
    pthImg = Path("2d-stylized-faceted-low-poly--a-pose.png")
    dirOut = Path("out")
    prompt = (
        "stylized low-poly flat-shaded young woman character in symmetric A-pose, "
        "clean hard-edged polygonal facets, untextured matte solid color blocks, "
        "chunky faceted blonde hair, solid light-gray t-shirt, solid slate-blue pants, "
        "off-white sneakers"
    )

    # pass 1: generate and inspect raw mesh first (doRig=False)
    if True:
        runPipeline(
            lstPthImg=[pthImg],
            prompt=prompt,
            dirOut=dirOut,
            doRig=False,
            lstAnimPresets=None,
            assetIdExisting=""
        )

    # pass 2a: list valid human_XXXXXX animation ids (0 credits)
    if False:
        listAnimations(category="human")
        """
            human_000089   | walking                | travel   |  1.0s | Walking
            human_000030   | joyful jump            | in_place |  1.9s | Joyful jump, jumping happily

            human_000092   | idle                   | in_place | 16.6s | Standing idle
            human_000047   | running jump           | travel   |  0.9s | Running jump
            human_000052   | salute                 | in_place |  2.8s | Saluting
            human_000079   | salsa dancing          | in_place |  4.5s | Salsa dancing
            human_000118   | sprint loop            | in_place |  0.6s | Sprints forward.

            human_000142   | sit                    | in_place |  1.6s | Remains seated.
            human_000148   | sleep                  | in_place |  1.7s | Lies on one side.
        """

    # pass 2b: paste chosen human_XXXXXX ids into lstAnimPresets and flip to True
    if False:
        runPipeline(
            lstPthImg=[pthImg],
            prompt=prompt,
            dirOut=dirOut,
            doRig=True,
            lstAnimPresets=[
                "human_000089",
                "human_000030",
                "human_000092",
                "human_000047",
                "human_000052",
                "human_000079",
                "human_000118",
                "human_000142",
                "human_000148",
            ],
            inPlace=True,
            assetIdExisting="369e0afa-62e0-4c0e-82aa-939750498553"
        )
