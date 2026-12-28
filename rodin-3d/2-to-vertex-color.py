# converting textured rigged glb into untextured vertex-colored glb without blender
# uv pip install --system --break-system-packages pygltflib numpy pillow

import io
import sys
from   pathlib   import Path
import numpy     as np
from   PIL       import Image
import pygltflib

def stackTrace(e):
    print(e)


DCT_DTYPE = {
    5120: np.int8,
    5121: np.uint8,
    5122: np.int16,
    5123: np.uint16,
    5125: np.uint32,
    5126: np.float32,
}

DCT_COMP_COUNT = {
    "SCALAR": 1,
    "VEC2":   2,
    "VEC3":   3,
    "VEC4":   4,
    "MAT2":   4,
    "MAT3":   9,
    "MAT4":   16,
}

LST_STRIP_EXT = [
    "EXT_texture_webp",
    "KHR_texture_transform",
    "KHR_texture_basisu",
]


# reading strided or tightly packed accessor into contiguous numpy array
def readAccessor(gltf: pygltflib.GLTF2, blob: bytes, accIdx: int) -> np.ndarray:
    acc     = gltf.accessors[accIdx]
    bv      = gltf.bufferViews[acc.bufferView]
    dtype   = np.dtype(DCT_DTYPE[acc.componentType])
    cntComp = DCT_COMP_COUNT[acc.type]
    offBv   = bv.byteOffset or 0
    offAcc  = acc.byteOffset or 0
    offAll  = offBv + offAcc
    szItem  = dtype.itemsize
    szElem  = szItem * cntComp
    stride  = bv.byteStride if bv.byteStride else szElem

    if cntComp == 1:
        arr = np.ndarray(
            shape=(acc.count,),
            dtype=dtype,
            buffer=blob,
            offset=offAll,
            strides=(stride,),
        ).copy()
        return arr

    arr = np.ndarray(
        shape=(acc.count, cntComp),
        dtype=dtype,
        buffer=blob,
        offset=offAll,
        strides=(stride, szItem),
    ).copy()
    return arr


# converting srgb channel range [0, 1] into gltf-required linear color space
def srgbToLinear(arrSrgb: np.ndarray) -> np.ndarray:
    arrLin = np.where(
        arrSrgb <= 0.04045,
        arrSrgb / 12.92,
        np.power((arrSrgb + 0.055) / 1.055, 2.4),
    )
    return arrLin.astype(np.float32)


# extracting linear rgb image array and linear baseColorFactor from material
def extractMaterialColor(
    gltf:   pygltflib.GLTF2,
    blob:   bytes,
    matIdx: int | None
) -> tuple[np.ndarray | None, np.ndarray]:
    arrFactor = np.array([1.0, 1.0, 1.0], dtype=np.float32)
    if matIdx is None or not gltf.materials:
        return None, arrFactor

    mat = gltf.materials[matIdx]
    pbr = mat.pbrMetallicRoughness
    if pbr is None:
        return None, arrFactor

    if pbr.baseColorFactor and len(pbr.baseColorFactor) >= 3:
        arrFactor = np.array(pbr.baseColorFactor[:3], dtype=np.float32)

    texInfo = pbr.baseColorTexture
    if texInfo is None:
        return None, arrFactor

    tex = gltf.textures[texInfo.index]
    imgIdx = tex.source
    # handling webp textures stored inside EXT_texture_webp extension
    if imgIdx is None and tex.extensions:
        extWebp = tex.extensions.get("EXT_texture_webp")
        if extWebp is not None:
            imgIdx = extWebp.get("source")

    if imgIdx is None:
        return None, arrFactor

    imgObj = gltf.images[imgIdx]
    if imgObj.bufferView is None:
        return None, arrFactor

    bv     = gltf.bufferViews[imgObj.bufferView]
    offBv  = bv.byteOffset or 0
    rawImg = blob[offBv : offBv + bv.byteLength]
    pilImg = Image.open(io.BytesIO(rawImg)).convert("RGB")
    arrRgb = np.asarray(pilImg, dtype=np.float32) / 255.0
    arrLin = srgbToLinear(arrRgb)
    return arrLin, arrFactor


# sampling linear texture with gltf upper-left uv origin
def sampleTexture(arrLinImg: np.ndarray, arrUv: np.ndarray) -> np.ndarray:
    h, w, _ = arrLinImg.shape
    u = arrUv[:, 0]
    v = arrUv[:, 1]

    # wrapping only coordinates outside [0, 1] to prevent uv atlas seam bleed at 1.0
    u = np.where((u < 0.0) | (u > 1.0), np.mod(u, 1.0), u)
    v = np.where((v < 0.0) | (v > 1.0), np.mod(v, 1.0), v)
    u = np.clip(u, 0.0, 1.0)
    v = np.clip(v, 0.0, 1.0)

    px = np.clip(np.round(u * (w - 1)).astype(np.int64), 0, w - 1)
    py = np.clip(np.round(v * (h - 1)).astype(np.int64), 0, h - 1)
    return arrLinImg[py, px]


# appending numpy array to staging binary buffer with 4-byte gltf alignment
def appendAccessor(
    gltf:       pygltflib.GLTF2,
    bufWork:    bytearray,
    arr:        np.ndarray,
    compType:   int,
    accType:    str,
    normalized: bool = False,
    withMinMax: bool = False,
) -> int:
    pad = (4 - (len(bufWork) % 4)) % 4
    if pad:
        bufWork.extend(b"\x00" * pad)

    raw   = np.ascontiguousarray(arr).tobytes()
    off   = len(bufWork)
    bufWork.extend(raw)

    bv = pygltflib.BufferView(
        buffer=0,
        byteOffset=off,
        byteLength=len(raw),
        target=pygltflib.ARRAY_BUFFER,
    )
    bvIdx = len(gltf.bufferViews)
    gltf.bufferViews.append(bv)

    arrMin = None
    arrMax = None
    if withMinMax:
        arrMin = arr.min(axis=0).astype(float).tolist()
        arrMax = arr.max(axis=0).astype(float).tolist()

    acc = pygltflib.Accessor(
        bufferView=bvIdx,
        byteOffset=0,
        componentType=compType,
        normalized=normalized,
        count=int(arr.shape[0]),
        type=accType,
        min=arrMin,
        max=arrMax,
    )
    accIdx = len(gltf.accessors)
    gltf.accessors.append(acc)
    return accIdx


# removing unreferenced accessors, bufferviews, and stripped texture bytes
def compactBinary(gltf: pygltflib.GLTF2, bufWork: bytearray) -> bytes:
    setAcc = set()

    for idx1, mesh in enumerate(gltf.meshes or []):
        for idx2, prim in enumerate(mesh.primitives or []):
            if prim.indices is not None:
                setAcc.add(prim.indices)
            dctAttr = prim.attributes.__dict__
            for idx3, tpl in enumerate(dctAttr.items()):
                strKey, valIdx = tpl
                if valIdx is not None:
                    setAcc.add(valIdx)
            for idx3, tgt in enumerate(prim.targets or []):
                for idx4, tpl in enumerate(tgt.__dict__.items()):
                    strKey, valIdx = tpl
                    if valIdx is not None:
                        setAcc.add(valIdx)

    for idx1, skin in enumerate(gltf.skins or []):
        if skin.inverseBindMatrices is not None:
            setAcc.add(skin.inverseBindMatrices)

    for idx1, anim in enumerate(gltf.animations or []):
        for idx2, smp in enumerate(anim.samplers or []):
            if smp.input is not None:
                setAcc.add(smp.input)
            if smp.output is not None:
                setAcc.add(smp.output)

    lstNewAcc = []
    lstNewBv  = []
    dctAccMap = {}
    dctBvMap  = {}
    bufNew    = bytearray()

    def copyBv(oldBvIdx: int) -> int:
        if oldBvIdx in dctBvMap:
            return dctBvMap[oldBvIdx]

        oldBv = gltf.bufferViews[oldBvIdx]
        off   = oldBv.byteOffset or 0
        ln    = oldBv.byteLength

        pad = (4 - (len(bufNew) % 4)) % 4
        if pad:
            bufNew.extend(b"\x00" * pad)

        newOff = len(bufNew)
        bufNew.extend(bufWork[off : off + ln])

        newBv = pygltflib.BufferView(
            buffer=0,
            byteOffset=newOff,
            byteLength=ln,
            byteStride=oldBv.byteStride,
            target=oldBv.target,
        )
        newIdx = len(lstNewBv)
        lstNewBv.append(newBv)
        dctBvMap[oldBvIdx] = newIdx
        return newIdx

    lstSortedAcc = sorted(setAcc)
    for idx1, oldAccIdx in enumerate(lstSortedAcc):
        acc = gltf.accessors[oldAccIdx]
        if acc.bufferView is not None:
            acc.bufferView = copyBv(acc.bufferView)
        if acc.sparse is not None:
            if acc.sparse.indices is not None:
                acc.sparse.indices.bufferView = copyBv(acc.sparse.indices.bufferView)
            if acc.sparse.values is not None:
                acc.sparse.values.bufferView = copyBv(acc.sparse.values.bufferView)

        dctAccMap[oldAccIdx] = len(lstNewAcc)
        lstNewAcc.append(acc)

    # remapping accessor references across meshes, skins, and animations
    for idx1, mesh in enumerate(gltf.meshes or []):
        for idx2, prim in enumerate(mesh.primitives or []):
            if prim.indices is not None:
                prim.indices = dctAccMap[prim.indices]
            dctAttr = prim.attributes.__dict__
            for idx3, tpl in enumerate(dctAttr.items()):
                strKey, valIdx = tpl
                if valIdx is not None:
                    setattr(prim.attributes, strKey, dctAccMap[valIdx])
            for idx3, tgt in enumerate(prim.targets or []):
                for idx4, tpl in enumerate(tgt.__dict__.items()):
                    strKey, valIdx = tpl
                    if valIdx is not None:
                        setattr(tgt, strKey, dctAccMap[valIdx])

    for idx1, skin in enumerate(gltf.skins or []):
        if skin.inverseBindMatrices is not None:
            skin.inverseBindMatrices = dctAccMap[skin.inverseBindMatrices]

    for idx1, anim in enumerate(gltf.animations or []):
        for idx2, smp in enumerate(anim.samplers or []):
            if smp.input is not None:
                smp.input = dctAccMap[smp.input]
            if smp.output is not None:
                smp.output = dctAccMap[smp.output]

    padEnd = (4 - (len(bufNew) % 4)) % 4
    if padEnd:
        bufNew.extend(b"\x00" * padEnd)

    gltf.accessors   = lstNewAcc
    gltf.bufferViews = lstNewBv
    gltf.buffers     = [pygltflib.Buffer(byteLength=len(bufNew))]
    return bytes(bufNew)


# baking baseColorTexture into COLOR_0 while keeping rig, skinning, and animations
def convertGlbToVertexColors(
    pthIn:       Path,
    pthOut:      Path,
    isFlatColor: bool = True,
):
    try:
        gltf    = pygltflib.GLTF2().load(str(pthIn))
        rawBlob = gltf.binary_blob()
        if rawBlob is None:
            raise RuntimeError(f"missing binary blob in {pthIn}")

        bufWork = bytearray(rawBlob)
        cntTriTotal = 0

        for idx1, mesh in enumerate(gltf.meshes or []):
            for idx2, prim in enumerate(mesh.primitives or []):
                if prim.mode not in (None, pygltflib.TRIANGLES):
                    raise RuntimeError(f"unsupported primitive mode: {prim.mode}")

                posIdx = prim.attributes.POSITION
                if posIdx is None:
                    continue

                arrPos = readAccessor(gltf, rawBlob, posIdx).astype(np.float32)
                if prim.indices is not None:
                    arrIdx = readAccessor(gltf, rawBlob, prim.indices).astype(np.int64)
                else:
                    arrIdx = np.arange(arrPos.shape[0], dtype=np.int64)

                cntTri = arrIdx.shape[0] // 3
                cntTriTotal += cntTri
                arrIdx = arrIdx[: cntTri * 3]

                # unindexing triangles so each polygon owns sharp normals and isolated colors
                arrPosNew = arrPos[arrIdx].astype(np.float32)
                arrTriPos = arrPosNew.reshape(cntTri, 3, 3)
                vecA      = arrTriPos[:, 1, :] - arrTriPos[:, 0, :]
                vecB      = arrTriPos[:, 2, :] - arrTriPos[:, 0, :]
                arrFNorm  = np.cross(vecA, vecB)
                arrLen    = np.linalg.norm(arrFNorm, axis=1, keepdims=True)
                arrLen    = np.where(arrLen < 1e-8, 1.0, arrLen)
                arrFNorm  = (arrFNorm / arrLen).astype(np.float32)
                arrNormNew = np.repeat(arrFNorm, 3, axis=0)

                arrLinImg, arrFactor = extractMaterialColor(gltf, rawBlob, prim.material)
                uvIdx = prim.attributes.TEXCOORD_0

                if arrLinImg is not None and uvIdx is not None:
                    arrUv    = readAccessor(gltf, rawBlob, uvIdx).astype(np.float32)
                    arrUvNew = arrUv[arrIdx]
                    if isFlatColor:
                        # averaging centroid and 3 inner points per triangle to avoid uv seam noise
                        arrTriUv = arrUvNew.reshape(cntTri, 3, 2)
                        uvC      = arrTriUv.mean(axis=1)
                        col0     = sampleTexture(arrLinImg, uvC)
                        col1     = sampleTexture(arrLinImg, 0.5 * uvC + 0.5 * arrTriUv[:, 0, :])
                        col2     = sampleTexture(arrLinImg, 0.5 * uvC + 0.5 * arrTriUv[:, 1, :])
                        col3     = sampleTexture(arrLinImg, 0.5 * uvC + 0.5 * arrTriUv[:, 2, :])
                        arrFCol  = (col0 + col1 + col2 + col3) * 0.25 * arrFactor
                        arrFCol  = np.clip(arrFCol, 0.0, 1.0).astype(np.float32)
                        arrColNew = np.repeat(arrFCol, 3, axis=0)
                    else:
                        # sampling per vertex for simple linear gradients across polygons
                        arrColNew = sampleTexture(arrLinImg, arrUvNew) * arrFactor
                        arrColNew = np.clip(arrColNew, 0.0, 1.0).astype(np.float32)
                else:
                    arrColNew = np.tile(arrFactor, (arrPosNew.shape[0], 1)).astype(np.float32)

                dctNewAttr = {
                    "POSITION": appendAccessor(
                        gltf, bufWork, arrPosNew, pygltflib.FLOAT, "VEC3", withMinMax=True
                    ),
                    "NORMAL": appendAccessor(
                        gltf, bufWork, arrNormNew, pygltflib.FLOAT, "VEC3"
                    ),
                    "COLOR_0": appendAccessor(
                        gltf, bufWork, arrColNew, pygltflib.FLOAT, "VEC3"
                    ),
                }

                # re-indexing skinning attributes to match unindexed vertices
                lstSkinKeys = ["JOINTS_0", "WEIGHTS_0", "JOINTS_1", "WEIGHTS_1"]
                for idx3, strKey in enumerate(lstSkinKeys):
                    oldAttrIdx = getattr(prim.attributes, strKey, None)
                    if oldAttrIdx is not None:
                        oldAcc  = gltf.accessors[oldAttrIdx]
                        arrSkin = readAccessor(gltf, rawBlob, oldAttrIdx)[arrIdx]
                        dctNewAttr[strKey] = appendAccessor(
                            gltf,
                            bufWork,
                            arrSkin,
                            oldAcc.componentType,
                            oldAcc.type,
                            normalized=bool(oldAcc.normalized),
                        )

                prim.attributes = pygltflib.Attributes(**dctNewAttr)
                prim.indices    = None
                prim.targets    = []
                prim.material   = 0

        # replacing textured materials with single matte untextured material
        matMatte = pygltflib.Material(
            name="vcol_matte",
            pbrMetallicRoughness=pygltflib.PbrMetallicRoughness(
                baseColorFactor=[1.0, 1.0, 1.0, 1.0],
                metallicFactor=0.0,
                roughnessFactor=0.85,
            ),
        )
        gltf.materials = [matMatte]
        gltf.textures  = []
        gltf.images    = []
        gltf.samplers  = []

        if gltf.extensionsUsed:
            lstKeepUsed = []
            for idx1, extName in enumerate(gltf.extensionsUsed):
                if extName not in LST_STRIP_EXT:
                    lstKeepUsed.append(extName)
            gltf.extensionsUsed = lstKeepUsed

        if gltf.extensionsRequired:
            lstKeepReq = []
            for idx1, extName in enumerate(gltf.extensionsRequired):
                if extName not in LST_STRIP_EXT:
                    lstKeepReq.append(extName)
            gltf.extensionsRequired = lstKeepReq

        binCompact = compactBinary(gltf, bufWork)
        gltf.set_binary_blob(binCompact)

        pthOut.parent.mkdir(parents=True, exist_ok=True)
        gltf.save(str(pthOut))

        szInKb  = pthIn.stat().st_size / 1024.0
        szOutKb = pthOut.stat().st_size / 1024.0
        print(f"converted {pthIn} -> {pthOut} ({cntTriTotal} tris, {szInKb:.1f} KB -> {szOutKb:.1f} KB)")
    except Exception as exc:
        stackTrace(exc)
        print("convertGlbToVertexColors failed")
        raise


if __name__ == "__main__":
    # pthIn  = Path("out/ducky-chunky/rigged/rigged.glb")
    pthIn  = Path("out/ducky-chunky/rigged/base_basic_shaded.glb")
    pthOut = Path("out/ducky-chunky/rigged/ducky_vcol_flat.glb")

    # isFlatColor=True:  solid color per polygon  
    # isFlatColor=False: simple gradient across polygons
    convertGlbToVertexColors(pthIn, pthOut, isFlatColor=False)
