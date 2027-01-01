# converting textured rigged glb into untextured vertex-colored glb without blender
# uv pip install --system --break-system-packages pygltflib numpy pillow

import base64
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
def readAccessor(
    gltf:            pygltflib.GLTF2,
    blob:            bytes,
    accIdx:          int,
    applyNormalized: bool = False,
) -> np.ndarray:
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
    else:
        arr = np.ndarray(
            shape=(acc.count, cntComp),
            dtype=dtype,
            buffer=blob,
            offset=offAll,
            strides=(stride, szItem),
        ).copy()

    # dequantizing normalized integer uvs back into [0, 1] float range
    if applyNormalized and acc.normalized:
        if acc.componentType == 5121:
            return arr.astype(np.float32) / 255.0
        if acc.componentType == 5123:
            return arr.astype(np.float32) / 65535.0
        if acc.componentType == 5120:
            return np.maximum(arr.astype(np.float32) / 127.0, -1.0)
        if acc.componentType == 5122:
            return np.maximum(arr.astype(np.float32) / 32767.0, -1.0)

    return arr


# converting srgb channel range [0, 1] into gltf-required linear color space
def srgbToLinear(arrSrgb: np.ndarray) -> np.ndarray:
    arrLin = np.where(
        arrSrgb <= 0.04045,
        arrSrgb / 12.92,
        np.power((arrSrgb + 0.055) / 1.055, 2.4),
    )
    return arrLin.astype(np.float32)


# decoding gltf image bytes from binary bufferview or embedded data uri
def decodeGltfImage(gltf: pygltflib.GLTF2, blob: bytes, texIdx: int) -> np.ndarray | None:
    tex    = gltf.textures[texIdx]
    imgIdx = tex.source
    # handling webp textures stored inside EXT_texture_webp extension
    if imgIdx is None and tex.extensions:
        extWebp = tex.extensions.get("EXT_texture_webp")
        if extWebp is not None:
            imgIdx = extWebp.get("source")

    if imgIdx is None:
        return None

    imgObj = gltf.images[imgIdx]
    rawImg = None
    if imgObj.bufferView is not None:
        bv     = gltf.bufferViews[imgObj.bufferView]
        offBv  = bv.byteOffset or 0
        rawImg = blob[offBv : offBv + bv.byteLength]
    elif imgObj.uri and imgObj.uri.startswith("data:"):
        lstUri = imgObj.uri.split(",", 1)
        if len(lstUri) == 2:
            rawImg = base64.b64decode(lstUri[1])

    if rawImg is None:
        return None

    pilImg = Image.open(io.BytesIO(rawImg)).convert("RGB")
    arrRgb = np.asarray(pilImg, dtype=np.float32) / 255.0
    return srgbToLinear(arrRgb)


# extracting linear rgb texture, factor, uv channel, and KHR_texture_transform from material
def extractMaterialColor(
    gltf:   pygltflib.GLTF2,
    blob:   bytes,
    matIdx: int | None
) -> tuple[np.ndarray | None, np.ndarray, int, dict | None]:
    arrWhite = np.array([1.0, 1.0, 1.0], dtype=np.float32)
    if matIdx is None or not gltf.materials:
        return None, arrWhite, 0, None

    mat = gltf.materials[matIdx]
    pbr = mat.pbrMetallicRoughness

    arrBase = arrWhite.copy()
    texBase = None
    if pbr is not None:
        if pbr.baseColorFactor and len(pbr.baseColorFactor) >= 3:
            arrBase = np.array(pbr.baseColorFactor[:3], dtype=np.float32)
        texBase = pbr.baseColorTexture

    arrEmis = np.array([0.0, 0.0, 0.0], dtype=np.float32)
    if mat.emissiveFactor and len(mat.emissiveFactor) >= 3:
        arrEmis = np.array(mat.emissiveFactor[:3], dtype=np.float32)
    texEmis = mat.emissiveTexture

    print(
        f"\tmat[{matIdx}] name={mat.name!r} "
        f"baseTex={texBase.index if texBase else None} baseFac={arrBase.tolist()} "
        f"emisTex={texEmis.index if texEmis else None} emisFac={arrEmis.tolist()} "
        f"ext={list(mat.extensions.keys()) if mat.extensions else []}"
    )

    texPick   = None
    arrFactor = arrWhite.copy()
    srcKind   = "fallback"

    # preferring active baseColorTexture; falling back to emissiveTexture used by shaded exports
    if texBase is not None and bool(np.any(arrBase > 1e-4)):
        texPick   = texBase
        arrFactor = arrBase
        srcKind   = "baseColorTexture"
    elif texEmis is not None:
        texPick   = texEmis
        arrFactor = arrEmis if bool(np.any(arrEmis > 1e-4)) else arrWhite.copy()
        srcKind   = "emissiveTexture"
    elif mat.extensions and "KHR_materials_pbrSpecularGlossiness" in mat.extensions:
        extSg   = mat.extensions["KHR_materials_pbrSpecularGlossiness"]
        diffFac = extSg.get("diffuseFactor")
        if diffFac and len(diffFac) >= 3:
            arrFactor = np.array(diffFac[:3], dtype=np.float32)
        diffTex = extSg.get("diffuseTexture")
        if diffTex is not None:
            texIdx   = diffTex["index"]
            uvSet    = diffTex.get("texCoord", 0)
            extXform = (diffTex.get("extensions") or {}).get("KHR_texture_transform")
            if extXform and "texCoord" in extXform:
                uvSet = extXform["texCoord"]
            arrLin = decodeGltfImage(gltf, blob, texIdx)
            print(f"\tselected source=diffuseTexture texIdx={texIdx} uvSet={uvSet}")
            return arrLin, arrFactor, uvSet, extXform
    elif bool(np.any(arrBase > 1e-4)):
        print("\tselected source=baseColorFactor")
        return None, arrBase, 0, None
    elif bool(np.any(arrEmis > 1e-4)):
        print("\tselected source=emissiveFactor")
        return None, arrEmis, 0, None

    if texPick is None:
        print("\tselected source=default_white")
        return None, arrWhite, 0, None

    uvSet    = texPick.texCoord if texPick.texCoord is not None else 0
    extXform = None
    if texPick.extensions:
        extXform = texPick.extensions.get("KHR_texture_transform")
        if extXform and "texCoord" in extXform:
            uvSet = extXform["texCoord"]

    arrLin = decodeGltfImage(gltf, blob, texPick.index)
    print(f"\tselected source={srcKind} texIdx={texPick.index} uvSet={uvSet} hasXform={extXform is not None}")
    return arrLin, arrFactor, uvSet, extXform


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

    # preserving embedded image bufferviews when baseColorTexture is kept
    for idx1, img in enumerate(gltf.images or []):
        if img.bufferView is not None:
            img.bufferView = copyBv(img.bufferView)


    padEnd = (4 - (len(bufNew) % 4)) % 4
    if padEnd:
        bufNew.extend(b"\x00" * padEnd)

    gltf.accessors   = lstNewAcc
    gltf.bufferViews = lstNewBv
    gltf.buffers     = [pygltflib.Buffer(byteLength=len(bufNew))]
    return bytes(bufNew)


# applying KHR_texture_transform offset, scale, and rotation in gltf uv space
def applyUvTransform(arrUv: np.ndarray, extXform: dict | None) -> np.ndarray:
    if not extXform:
        return arrUv

    offset   = extXform.get("offset", [0.0, 0.0])
    scale    = extXform.get("scale", [1.0, 1.0])
    rotation = float(extXform.get("rotation", 0.0))

    u1 = arrUv[:, 0] * float(scale[0])
    v1 = arrUv[:, 1] * float(scale[1])
    c  = float(np.cos(rotation))
    s  = float(np.sin(rotation))

    arrOut = np.empty_like(arrUv, dtype=np.float32)
    arrOut[:, 0] = c * u1 + s * v1 + float(offset[0])
    arrOut[:, 1] = -s * u1 + c * v1 + float(offset[1])
    return arrOut


# baking baseColorTexture or emissiveTexture into COLOR_0 while keeping rig, skinning, and animations
def convertGlbToVertexColors(
    pthIn:       Path,
    pthOut:      Path,
    isFlatColor: bool = True,
    useUnlit:    bool = False,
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

                # unindexing triangles and computing flat face normals in float64 against underflow
                arrPosNew  = arrPos[arrIdx].astype(np.float32)
                arrTriPos  = arrPosNew.astype(np.float64).reshape(cntTri, 3, 3)
                vecA       = arrTriPos[:, 1, :] - arrTriPos[:, 0, :]
                vecB       = arrTriPos[:, 2, :] - arrTriPos[:, 0, :]
                arrFNorm   = np.cross(vecA, vecB)
                arrLen     = np.linalg.norm(arrFNorm, axis=1, keepdims=True)
                arrDeg     = arrLen < 1e-18
                arrLenSafe = np.where(arrDeg, 1.0, arrLen)
                arrFNorm   = arrFNorm / arrLenSafe
                arrFNorm   = np.where(arrDeg, np.array([0.0, 1.0, 0.0]), arrFNorm).astype(np.float32)
                arrNormNew = np.repeat(arrFNorm, 3, axis=0)

                arrLinImg, arrFactor, uvSet, extXform = extractMaterialColor(gltf, rawBlob, prim.material)
                strUvAttr = f"TEXCOORD_{uvSet}"
                uvIdx     = getattr(prim.attributes, strUvAttr, None)
                if uvIdx is None:
                    uvIdx = prim.attributes.TEXCOORD_0

                if arrLinImg is not None and uvIdx is not None:
                    arrUv    = readAccessor(gltf, rawBlob, uvIdx, applyNormalized=True).astype(np.float32)
                    arrUv    = applyUvTransform(arrUv, extXform)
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

                print(
                    f"\tprim[{idx1}.{idx2}] tris={cntTri} "
                    f"colMin={arrColNew.min(axis=0).round(3).tolist()} "
                    f"colMean={arrColNew.mean(axis=0).round(3).tolist()} "
                    f"colMax={arrColNew.max(axis=0).round(3).tolist()}"
                )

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
        dctMatExt = {"KHR_materials_unlit": {}} if useUnlit else {}
        matMatte = pygltflib.Material(
            name="vcol_matte",
            pbrMetallicRoughness=pygltflib.PbrMetallicRoughness(
                baseColorFactor=[1.0, 1.0, 1.0, 1.0],
                metallicFactor=0.0,
                roughnessFactor=0.85,
            ),
            extensions=dctMatExt,
        )
        gltf.materials = [matMatte]
        gltf.textures  = []
        gltf.images    = []
        gltf.samplers  = []

        lstKeepUsed = []
        for idx1, extName in enumerate(gltf.extensionsUsed or []):
            if extName not in LST_STRIP_EXT and extName != "KHR_materials_unlit":
                lstKeepUsed.append(extName)
        if useUnlit:
            lstKeepUsed.append("KHR_materials_unlit")
        gltf.extensionsUsed = lstKeepUsed

        lstKeepReq = []
        for idx1, extName in enumerate(gltf.extensionsRequired or []):
            if extName not in LST_STRIP_EXT and extName != "KHR_materials_unlit":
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


# applying flat face normals and matte pbr while preserving baseColorTexture, uvs, rig, and animations
def flattenGlbKeepBaseColor(
    pthIn:     Path,
    pthOut:    Path,
    roughness: float = 0.95,
    useUnlit:  bool  = False,
):
    try:
        gltf    = pygltflib.GLTF2().load(str(pthIn))
        rawBlob = gltf.binary_blob()
        if rawBlob is None:
            raise RuntimeError(f"missing binary blob in {pthIn}")

        bufWork     = bytearray(rawBlob)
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

                # unindexing triangles and computing flat face normals in float64 against underflow
                arrPosNew  = arrPos[arrIdx].astype(np.float32)
                arrTriPos  = arrPosNew.astype(np.float64).reshape(cntTri, 3, 3)
                vecA       = arrTriPos[:, 1, :] - arrTriPos[:, 0, :]
                vecB       = arrTriPos[:, 2, :] - arrTriPos[:, 0, :]
                arrFNorm   = np.cross(vecA, vecB)
                arrLen     = np.linalg.norm(arrFNorm, axis=1, keepdims=True)
                arrDeg     = arrLen < 1e-18
                arrLenSafe = np.where(arrDeg, 1.0, arrLen)
                arrFNorm   = arrFNorm / arrLenSafe
                arrFNorm   = np.where(arrDeg, np.array([0.0, 1.0, 0.0]), arrFNorm).astype(np.float32)
                arrNormNew = np.repeat(arrFNorm, 3, axis=0)

                dctNewAttr = {
                    "POSITION": appendAccessor(
                        gltf, bufWork, arrPosNew, pygltflib.FLOAT, "VEC3", withMinMax=True
                    ),
                    "NORMAL": appendAccessor(
                        gltf, bufWork, arrNormNew, pygltflib.FLOAT, "VEC3"
                    ),
                }

                # re-indexing uvs and skinning attributes to match unindexed vertices
                lstKeepKeys = [
                    "TEXCOORD_0", "TEXCOORD_1",
                    "JOINTS_0", "WEIGHTS_0", "JOINTS_1", "WEIGHTS_1",
                ]
                for idx3, strKey in enumerate(lstKeepKeys):
                    oldAttrIdx = getattr(prim.attributes, strKey, None)
                    if oldAttrIdx is not None:
                        oldAcc  = gltf.accessors[oldAttrIdx]
                        arrAttr = readAccessor(gltf, rawBlob, oldAttrIdx)[arrIdx]
                        dctNewAttr[strKey] = appendAccessor(
                            gltf,
                            bufWork,
                            arrAttr,
                            oldAcc.componentType,
                            oldAcc.type,
                            normalized=bool(oldAcc.normalized),
                        )

                prim.attributes = pygltflib.Attributes(**dctNewAttr)
                prim.indices    = None
                prim.targets    = []

        # stripping normal, occlusion, and metallic-roughness maps while keeping baseColorTexture
        setKeepTex = set()
        for idx1, mat in enumerate(gltf.materials or []):
            pbr = mat.pbrMetallicRoughness
            if pbr is None:
                pbr = pygltflib.PbrMetallicRoughness()
                mat.pbrMetallicRoughness = pbr

            # promoting emissiveTexture from shaded exports when baseColorTexture is absent
            if pbr.baseColorTexture is None and mat.emissiveTexture is not None:
                pbr.baseColorTexture = pygltflib.TextureInfo(
                    index=mat.emissiveTexture.index,
                    texCoord=mat.emissiveTexture.texCoord,
                    extensions=mat.emissiveTexture.extensions,
                )
                pbr.baseColorFactor = [1.0, 1.0, 1.0, 1.0]

            pbr.metallicRoughnessTexture = None
            pbr.metallicFactor           = 0.0
            pbr.roughnessFactor          = float(roughness)

            mat.normalTexture    = None
            mat.occlusionTexture = None
            mat.emissiveTexture  = None
            mat.emissiveFactor   = [0.0, 0.0, 0.0]
            mat.extensions       = {"KHR_materials_unlit": {}} if useUnlit else {}

            if pbr.baseColorTexture is not None:
                setKeepTex.add(pbr.baseColorTexture.index)

        # compacting textures, images, and samplers down to referenced baseColorTexture entries
        lstNewTex = []
        lstNewImg = []
        lstNewSmp = []
        dctTexMap = {}
        dctImgMap = {}
        dctSmpMap = {}

        for idx1, oldTexIdx in enumerate(sorted(setKeepTex)):
            tex = gltf.textures[oldTexIdx]

            if tex.source is not None:
                if tex.source not in dctImgMap:
                    dctImgMap[tex.source] = len(lstNewImg)
                    lstNewImg.append(gltf.images[tex.source])
                tex.source = dctImgMap[tex.source]

            if tex.extensions and "EXT_texture_webp" in tex.extensions:
                oldWebpSrc = tex.extensions["EXT_texture_webp"].get("source")
                if oldWebpSrc is not None:
                    if oldWebpSrc not in dctImgMap:
                        dctImgMap[oldWebpSrc] = len(lstNewImg)
                        lstNewImg.append(gltf.images[oldWebpSrc])
                    tex.extensions["EXT_texture_webp"]["source"] = dctImgMap[oldWebpSrc]

            if tex.sampler is not None:
                if tex.sampler not in dctSmpMap:
                    dctSmpMap[tex.sampler] = len(lstNewSmp)
                    lstNewSmp.append(gltf.samplers[tex.sampler])
                tex.sampler = dctSmpMap[tex.sampler]

            dctTexMap[oldTexIdx] = len(lstNewTex)
            lstNewTex.append(tex)

        for idx1, mat in enumerate(gltf.materials or []):
            pbr = mat.pbrMetallicRoughness
            if pbr is not None and pbr.baseColorTexture is not None:
                pbr.baseColorTexture.index = dctTexMap[pbr.baseColorTexture.index]

        gltf.textures = lstNewTex
        gltf.images   = lstNewImg
        gltf.samplers = lstNewSmp

        lstKeepUsed = []
        for idx1, extName in enumerate(gltf.extensionsUsed or []):
            if extName != "KHR_materials_unlit":
                lstKeepUsed.append(extName)
        if useUnlit:
            lstKeepUsed.append("KHR_materials_unlit")
        gltf.extensionsUsed = lstKeepUsed

        lstKeepReq = []
        for idx1, extName in enumerate(gltf.extensionsRequired or []):
            if extName != "KHR_materials_unlit":
                lstKeepReq.append(extName)
        gltf.extensionsRequired = lstKeepReq

        binCompact = compactBinary(gltf, bufWork)
        gltf.set_binary_blob(binCompact)

        pthOut.parent.mkdir(parents=True, exist_ok=True)
        gltf.save(str(pthOut))

        szInKb  = pthIn.stat().st_size / 1024.0
        szOutKb = pthOut.stat().st_size / 1024.0
        print(f"flattened {pthIn} -> {pthOut} ({cntTriTotal} tris, {szInKb:.1f} KB -> {szOutKb:.1f} KB)")
    except Exception as exc:
        stackTrace(exc)
        print("flattenGlbKeepBaseColor failed")
        raise


if __name__ == "__main__":
    pthIn  = Path("out-2/mesh/mesh_lowpoly.glb")
    pthIn  = Path("out-2/rigged/rigged_animated.glb")

    # isFlatColor=True:  solid color per polygon
    # isFlatColor=False: simple gradient across polygons
    # useUnlit=False:    lit matte pbr (needs scene light in threejs.org/editor)
    # useUnlit=True:     self-lit via KHR_materials_unlit (visible without lights)
    convertGlbToVertexColors(
        pthIn,
        pthIn.with_name("z1-solid.glb")  ,
        isFlatColor=True,
        useUnlit=False,
    )
    convertGlbToVertexColors(
        pthIn,
        pthIn.with_name("z2-gradient.glb")  ,
        isFlatColor=False,
        useUnlit=False,
    )
    flattenGlbKeepBaseColor(
        pthIn,
        pthIn.with_name("z3-_basecolor.glb")  ,
        roughness=0.95,
        useUnlit=False,
    )
