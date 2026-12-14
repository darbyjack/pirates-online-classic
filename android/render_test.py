"""Minimal Panda3D rendering regression scenes (Phase 4).

One static grid of known-geometry cases against a magenta background,
saved to a PNG for pixel-diffing on host and Android:

  row 1: untextured vertex-color quads (indexed / reversed winding /
         reversed + two-sided)
  row 2: textured quads (indexed / non-indexed / triangle strip /
         connected strips with degenerate joins)
  row 3: alpha gradient (MAlpha), alpha-test foliage card,
         luminance texture, luminance-alpha texture
  row 4: DirectGUI frame+button, multi-stage texture, repeat-wrapped
         checker (large quad), backface foliage (mirrored card)

Expected colors are documented per case in CASES below; the host
analysis (and the on-device screenshot) is compared cell by cell.
Run under Xvfb on desktop or as the frozen Android entry point.
Output path: $POC_RENDER_TEST_OUT or <files>/render-test.png.
"""

import os
import sys

from direct.showbase.ShowBase import ShowBase
from panda3d.core import (Geom, GeomNode, GeomPrimitive, GeomTriangles,
                          GeomTristrips, GeomVertexData, GeomVertexFormat,
                          GeomVertexWriter,
                          LVector3f, NodePath, Texture, TextureStage,
                          TransparencyAttrib, AlphaTestAttrib, loadPrcFileData)

_IS_ANDROID = bool(os.environ.get('POC_ANDROID_FILES_DIR')) or \
    sys.platform == 'android'
# Optional per-run PRC overrides (Phase 4 experiment matrix): push
# render-test.prc into the app files dir to toggle config without a
# rebuild. Loaded before window/GSG creation, like the real boot.
_extra_prc = ''
try:
    _prc_path = os.path.join(
        os.environ.get('POC_ANDROID_FILES_DIR') or '.', 'render-test.prc')
    with open(_prc_path) as _f:
        _extra_prc = _f.read()
except Exception as _exc:
    print('POC_RENDER_TEST_PRC_READ_FAIL %r path=%s env=%r'
          % (_exc, _prc_path, os.environ.get('POC_ANDROID_FILES_DIR')),
          flush=True)
print('POC_RENDER_TEST_PRC len=%d %r' % (len(_extra_prc), _extra_prc[:80]),
      flush=True)
loadPrcFileData('poc-render-test', '''
%s
window-title Pirates Render Test
win-size 1280 720
sync-video true
notify-level-display info
%s
''' % ('load-display pandagles2\naux-display pandagles' if _IS_ANDROID else '',
     _extra_prc))

# Cell geometry in aspect2d units (1280x720 -> width 3.5556, height 2).
COLS = (-1.3333, -0.4444, 0.4444, 1.3333)
ROWS = (0.75, 0.25, -0.25, -0.75)
CW, CH = 0.42, 0.23  # half-width / half-height of each quad


def _tex_rgba(name, size, painter):
    tex = Texture(name)
    tex.setup2dTexture(size, size, Texture.TUnsignedByte, Texture.FRgba)
    data = bytearray(size * size * 4)
    for y in range(size):
        for x in range(size):
            r, g, b, a = painter(x, y, size)
            i = (y * size + x) * 4
            data[i:i + 4] = bytes((r, g, b, a))
    tex.setRamImage(bytes(data))
    tex.setMinfilter(Texture.FTLinear)
    tex.setMagfilter(Texture.FTLinear)
    tex.setWrapU(Texture.WMClamp)
    tex.setWrapV(Texture.WMClamp)
    return tex


def _tex_lum(name, size, painter, alpha2=False):
    tex = Texture(name)
    fmt = Texture.FLuminanceAlpha if alpha2 else Texture.FLuminance
    tex.setup2dTexture(size, size, Texture.TUnsignedByte, fmt)
    comps = 2 if alpha2 else 1
    data = bytearray(size * size * comps)
    for y in range(size):
        for x in range(size):
            vals = painter(x, y, size)
            i = (y * size + x) * comps
            for c, v in enumerate(vals):
                data[i + c] = v
    tex.setRamImage(bytes(data))
    tex.setMinfilter(Texture.FTLinear)
    tex.setMagfilter(Texture.FTLinear)
    tex.setWrapU(Texture.WMClamp)
    tex.setWrapV(Texture.WMClamp)
    return tex


def _quadrants(x, y, s):
    # Image row 0 is the TOP of the texture in Panda UV (v=1).
    top = y < s // 2
    left = x < s // 2
    if top and left:
        return (255, 0, 0, 255)      # red
    if top:
        return (0, 255, 0, 255)      # green
    if left:
        return (0, 0, 255, 255)      # blue
    return (255, 255, 0, 255)        # yellow


def _checker(x, y, s):
    v = 255 if ((x // 16) + (y // 16)) % 2 else 0
    return (v, v, v, 255)


def _alpha_gradient(x, y, s):
    return (255, 64, 255, int(255 * x / (s - 1)))


def _leaf(x, y, s):
    cx, cy = x - s / 2, y - s / 2
    d = (cx * cx + cy * cy) ** 0.5 / (s / 2)
    if d > 0.85:
        return (0, 200, 0, 0)
    vein = abs(cx) < 3 or abs(cy) < 3
    return (0, 120, 0, 255) if vein else (30, 220, 30, 255)


def _make_geom(kind):
    """Return a quad GeomNode covering [-1,1]x[-1,1] per `kind`.

    Vertices: 0=TL 1=TR 2=BL 3=BR with matching UVs/colors.
    kind: 'indexed', 'nonindexed', 'strip', 'connected', 'revindex'
    """
    # aspect2d quads live in the XZ plane facing -Y (the aspect2d
    # camera looks along +Y), exactly like CardMaker output:
    # 0=TL(-x,+z) 1=TR(+x,+z) 2=BL(-x,-z) 3=BR(+x,-z), normal (0,-1,0).
    # Front-facing (from the camera) winding: (0,2,1) and (1,2,3).
    pos = [(-1, 0, 1), (1, 0, 1), (-1, 0, -1), (1, 0, -1)]
    uv = [(0, 1), (1, 1), (0, 0), (1, 0)]
    col = [(1, 0, 0, 1), (0, 1, 0, 1), (0, 0, 1, 1), (1, 1, 0, 1)]
    fmt = GeomVertexFormat.getV3n3c4t2()
    vdata = GeomVertexData('poc-quad', fmt, Geom.UHStatic)
    pv = GeomVertexWriter(vdata, 'vertex')
    pn = GeomVertexWriter(vdata, 'normal')
    pc = GeomVertexWriter(vdata, 'color')
    pt = GeomVertexWriter(vdata, 'texcoord')

    def emit(i, at=None):
        p = pos[i] if at is None else at
        pv.addData3(*p)
        pn.addData3(0, -1, 0)
        pc.addData4(*col[i])
        pt.addData2(*uv[i])

    node = GeomNode('poc-quad')
    geom = Geom(vdata)
    if kind == 'indexed':
        for i in range(4):
            emit(i)
        prim = GeomTriangles(Geom.UHStatic)
        prim.setIndexType(GeomPrimitive.NT_uint16)
        prim.addVertices(0, 2, 1)
        prim.addVertices(1, 2, 3)
        prim.closePrimitive()
        geom.addPrimitive(prim)
    elif kind == 'revindex':
        for i in range(4):
            emit(i)
        prim = GeomTriangles(Geom.UHStatic)
        prim.setIndexType(GeomPrimitive.NT_uint16)
        prim.addVertices(0, 1, 2)
        prim.addVertices(1, 3, 2)
        prim.closePrimitive()
        geom.addPrimitive(prim)
    elif kind == 'nonindexed':
        for i in (0, 2, 1, 1, 2, 3):
            emit(i)
        prim = GeomTriangles(Geom.UHStatic)
        prim.addVertices(0, 1, 2)
        prim.addVertices(3, 4, 5)
        prim.closePrimitive()
        geom.addPrimitive(prim)
    elif kind == 'strip':
        for i in (0, 2, 1, 3):
            emit(i)
        prim = GeomTristrips(Geom.UHStatic)
        prim.addVertices(0, 1, 2, 3)
        prim.closePrimitive()
        geom.addPrimitive(prim)
    elif kind == 'connected':
        # Two side-by-side quads in ONE strip primitive joined by a
        # degenerate pair (the munger connected-strips scheme).
        # Strip order per quad (TL,BL,TR,BR); right quad shifted +x.
        pos2 = [(x + 0.9, 0, z) for (x, _y, z) in pos]
        order = [0, 2, 1, 3, 3, 4, 6, 5, 7]
        for i in order:
            if i < 4:
                emit(i)
            else:
                j = i - 4
                emit(j, at=pos2[j])
        prim = GeomTristrips(Geom.UHStatic)
        prim.addVertices(0, 1, 2, 3)
        prim.addNextVertices(5)
        prim.closePrimitive()
        geom.addPrimitive(prim)
    node.addGeom(geom)
    return NodePath(node)


def _place(parent, kind, col, row, scale_x=1.0):
    np = _make_geom(kind)
    np.reparentTo(parent)
    np.setPos(COLS[col], 0, ROWS[row])
    np.setScale(CW * scale_x, 1, CH)
    np.setLightOff()
    return np


class RenderTest(ShowBase):
    def __init__(self):
        super().__init__(windowType='none' if os.environ.get('POC_HEADLESS')
                         else 'window')
        self.setBackgroundColor(1, 0, 1, 1)  # magenta sentinel
        self.disableMouse()
        out = os.environ.get('POC_RENDER_TEST_OUT') or self._default_out()
        self._out_path = out

        quad_tex = _tex_rgba('poc-quadrants', 128, _quadrants)
        checker = _tex_rgba('poc-checker', 64, _checker)
        alpha_tex = _tex_rgba('poc-alpha', 128, _alpha_gradient)
        leaf_tex = _tex_rgba('poc-leaf', 128, _leaf)
        lum_tex = _tex_lum('poc-lum', 128,
                           lambda x, y, s: (int(255 * x / (s - 1)),))
        la_tex = _tex_lum('poc-la', 128,
                          lambda x, y, s: (int(255 * x / (s - 1)),
                                           255 if y < s // 2 else 0),
                          alpha2=True)

        root = NodePath('poc-grid')
        root.reparentTo(self.aspect2d)
        # Row 0: vertex-color geometry paths.
        _place(root, 'indexed', 0, 0)
        _place(root, 'revindex', 1, 0)                      # culled: magenta
        two = _place(root, 'revindex', 2, 0)
        two.setTwoSided(True)                               # visible, colors reversed tris
        _place(root, 'nonindexed', 3, 0)
        # Row 1: textured geometry paths.
        for col, kind in enumerate(('indexed', 'nonindexed', 'strip',
                                    'connected')):
            np = _place(root, kind, col, 1)
            np.setTexture(quad_tex)
            np.setColorOff()
            np.setTransparency(TransparencyAttrib.MNone)
        # Row 2: transparency / alpha paths.
        np = _place(root, 'indexed', 0, 2)
        np.setTexture(alpha_tex)
        np.setColorOff()
        np.setTransparency(TransparencyAttrib.MAlpha)
        np = _place(root, 'indexed', 1, 2)
        np.setTexture(leaf_tex)
        np.setColorOff()
        np.setTransparency(TransparencyAttrib.MAlpha)
        np.setAttrib(AlphaTestAttrib.make(AlphaTestAttrib.MGreater, 0.5))
        two = _place(root, 'indexed', 2, 2)
        two.setTexture(leaf_tex)
        two.setColorOff()
        two.setTransparency(TransparencyAttrib.MAlpha)
        two.setAttrib(AlphaTestAttrib.make(AlphaTestAttrib.MGreater, 0.5))
        two.setTwoSided(True)
        two.setScale(-CW, 1, CH)  # backface view of the card
        np = _place(root, 'indexed', 3, 2)
        np.setTexture(lum_tex)
        np.setColorOff()
        np.setTransparency(TransparencyAttrib.MNone)
        # Row 3: DirectGUI, multi-stage, repeat, luminance-alpha.
        from direct.gui.DirectGui import DirectButton, DirectFrame
        frame_tex = _tex_rgba('poc-frame', 64, lambda x, y, s:
                              (200, 160, 40, 255) if x < 6 or y < 6 or x > s - 7 or y > s - 7
                              else (30, 30, 30, 255))
        DirectFrame(parent=root, relief=None, frameTexture=frame_tex,
                    frameSize=(-CW, CW, -CH, CH),
                    pos=(COLS[0], 0, ROWS[3]))
        DirectButton(parent=root, relief=None, frameTexture=checker,
                     text='BTN', text_scale=0.09,
                     frameSize=(-CW * 0.8, CW * 0.8, -CH * 0.6, CH * 0.6),
                     pos=(COLS[0], 0, ROWS[3]))
        np = _place(root, 'indexed', 1, 3)
        stage2 = TextureStage('poc-multi')
        checker2 = _tex_rgba('poc-checker2', 64, _checker)
        checker2.setWrapU(Texture.WMRepeat)
        checker2.setWrapV(Texture.WMRepeat)
        np.setTexture(quad_tex, 1)
        np.setTexture(stage2, checker2)
        np.setColorOff()
        np.setTransparency(TransparencyAttrib.MNone)
        np = _place(root, 'indexed', 2, 3)
        checker.setWrapU(Texture.WMRepeat)
        checker.setWrapV(Texture.WMRepeat)
        np.setTexture(checker)
        np.setColorOff()
        np.setTexScale(TextureStage.getDefault(), 4, 4)
        np.setTransparency(TransparencyAttrib.MNone)
        np = _place(root, 'indexed', 3, 3)
        np.setTexture(la_tex)
        np.setColorOff()
        np.setTransparency(TransparencyAttrib.MAlpha)

        # Third scene (shot 3): real-BAM path replicas (Phase 4 census):
        # multi-strip tristrips in ONE primitive (degenerate-joined),
        # packed-color (NT_packed_dabc) vertex format, indexed tristrip
        # card order [0,1,3,2], mipmapped luminance/NPOT textures, and
        # solid frameColor DirectButtons (skin-tone swatch replica).
        self._scene3 = self._make_scene3(quad_tex, lum_tex, la_tex)
        self._scene3.hide()

        # Second scene (shot 2): big indexed grids straddling the
        # 65535-vertex uint16 limit.  Top: one uint32-indexed grid.
        # Bottom: same-size grid as two uint16-indexed halves.
        self._biggrid = self._make_biggrid()
        self._biggrid.hide()
        self._grid_root = root

        gsg = self.win.getGsg()
        for ext in ('GL_OES_element_index_uint', 'GL_OES_texture_npot',
                    'GL_EXT_texture_storage', 'GL_KHR_debug',
                    'GL_OES_standard_derivatives'):
            try:
                print('POC_RENDER_TEST_EXT %s=%s'
                      % (ext, gsg.hasExtension(ext)), flush=True)
            except Exception as exc:
                print('POC_RENDER_TEST_EXT %s ERR %r' % (ext, exc),
                      flush=True)

        from panda3d.core import ConfigVariableBool
        print('POC_RENDER_TEST_CFG connect=%r vertex_buffers=%r'
              % (ConfigVariableBool('connect-triangle-strips').getValue(),
                 ConfigVariableBool('vertex-buffers').getValue()),
              flush=True)
        print('POC_RENDER_TEST_READY out=%s' % out, flush=True)
        self.taskMgr.add(self._timer, 'poc-render-timer')

    def _packed_format(self):
        from panda3d.core import (GeomVertexArrayFormat, GeomVertexColumn,
                                  GeomVertexFormat)
        af = GeomVertexArrayFormat()
        af.addColumn('vertex', 3, GeomVertexColumn.NT_float32,
                     GeomVertexColumn.CPoint)
        af.addColumn('normal', 3, GeomVertexColumn.NT_float32,
                     GeomVertexColumn.CVector)
        # BAM packed color: num_components=1 dword (stride 36 total,
        # matching egg2bam 'ffffffIff'); registerFormat is required
        # before GeomVertexData accepts the format.
        af.addColumn('color', 1, GeomVertexColumn.NT_packed_dabc,
                     GeomVertexColumn.CColor)
        af.addColumn('texcoord', 2, GeomVertexColumn.NT_float32,
                     GeomVertexColumn.CTexcoord)
        fmt = GeomVertexFormat()
        fmt.addArray(af)
        return GeomVertexFormat.registerFormat(fmt)

    def _make_scene3(self, quad_tex, lum_tex, la_tex):
        from panda3d.core import GeomTristrips, GeomTriangles

        root = NodePath('poc-scene3')
        root.reparentTo(self.aspect2d)
        POS = [(-1, 0, 1), (1, 0, 1), (-1, 0, -1), (1, 0, -1)]
        UV = [(0, 1), (1, 1), (0, 0), (1, 0)]
        COL = [(1, 0, 0, 1), (0, 1, 0, 1), (0, 0, 1, 1), (1, 1, 0, 1)]

        def emit(pv, pn, pc, pt, pos, uv, col):
            pv.addData3(*pos)
            if pn is not None:
                pn.addData3(0, -1, 0)
            if pc is not None:
                pc.addData4(*col)
            if pt is not None:
                pt.addData2(*uv)

        def place(np, col_i, row_i):
            np.reparentTo(root)
            np.setPos(COLS[col_i], 0, ROWS[row_i])
            np.setScale(CW, 1, CH)
            np.setLightOff()
            return np

        def writers(vd):
            pv = GeomVertexWriter(vd, 'vertex')
            pn = GeomVertexWriter(vd, 'normal')
            try:
                pc = GeomVertexWriter(vd, 'color')
            except Exception:
                pc = None
            pt = GeomVertexWriter(vd, 'texcoord')
            return pv, pn, pc, pt

        # (0,0) multi-strip INDEXED tristrips, EXACT BAM layout: 4 mini
        # quads (2x2), index list with 2 degenerate gap indices between
        # strips, internal ranges set via setEnds like the BAM loader.
        fmt = GeomVertexFormat.getV3n3c4t2()
        vd = GeomVertexData('poc-ms', fmt, Geom.UHStatic)
        pv, pn, pc, pt = writers(vd)
        for mx in (-0.5, 0.5):
            for mz in (-0.5, 0.5):
                for i in (0, 2, 1, 3):  # TL,BL,TR,BR strip order
                    emit(pv, pn, pc, pt,
                         (POS[i][0] * 0.5 + mx, 0, POS[i][2] * 0.5 + mz),
                         UV[i], COL[i])
        prim = GeomTristrips(Geom.UHStatic)
        prim.setIndexType(GeomPrimitive.NT_uint16)
        bam_seq = []
        ends = []
        for s0 in (0, 4, 8, 12):
            bam_seq.extend((s0, s0 + 1, s0 + 2, s0 + 3))
            ends.append(len(bam_seq))
            bam_seq.extend((s0 + 3, s0 + 4 if s0 < 12 else s0 + 3))
        for v in bam_seq[:-2]:
            prim.addVertex(v)
        prim.closePrimitive()
        prim.setEnds(ends)
        print('POC_PRIM_BAMSTYLE numprim=%s ends=%s ranges=%s numverts=%s'
              % (prim.getNumPrimitives(), list(prim.getEnds()),
                 [(prim.getPrimitiveStart(i), prim.getPrimitiveEnd(i))
                  for i in range(prim.getNumPrimitives())],
                 prim.getNumVertices()), flush=True)
        print('POC_PRIM_INDICES %s'
              % ([prim.getVertex(i) for i in range(prim.getNumVertices())],),
              flush=True)
        pass  # munge probe inserted after geom creation below
        g = Geom(vd)
        g.addPrimitive(prim)
        node = GeomNode('poc-ms')
        node.addGeom(g)
        place(NodePath(node), 0, 0)
        try:
            _gsg = self.win.getGsg()
            _ctx = _gsg.getPreparedObjects().prepareGeomNow(g, _gsg)
            _mg = _ctx.getGeom()
            _mp = _mg.getPrimitive(0)
            print('POC_PRIM_MUNGED %s ends=%s rows=%s'
                  % ([_mp.getVertex(i) for i in range(_mp.getNumVertices())],
                     list(_mp.getEnds()),
                     _mg.getVertexData().getNumRows()), flush=True)
        except Exception as _exc:
            print('POC_PRIM_MUNGE_FAIL %r' % (_exc,), flush=True)
        # (0,0) control is cell (1,0) below: contiguous multi-close
        # strips without gaps/ends (previous construction).

        # (1,0) multi-strip INDEXED tristrips with PACKED color format
        # (BAM-exact: stride-36 NT_packed_dabc), same layout as (0,0).
        # (Non-indexed multi-strip was proven correct in earlier runs.)
        vd = GeomVertexData('poc-mspacked', self._packed_format(),
                            Geom.UHStatic)
        pv, pn, pc, pt = writers(vd)
        for mx in (-0.5, 0.5):
            for mz in (-0.5, 0.5):
                for i in (0, 2, 1, 3):
                    emit(pv, pn, pc, pt,
                         (POS[i][0] * 0.5 + mx, 0, POS[i][2] * 0.5 + mz),
                         UV[i], COL[i])
        prim2 = GeomTristrips(Geom.UHStatic)
        prim2.setIndexType(GeomPrimitive.NT_uint16)
        bam_seq2 = []
        ends2 = []
        for s0 in (0, 4, 8, 12):
            bam_seq2.extend((s0, s0 + 1, s0 + 2, s0 + 3))
            ends2.append(len(bam_seq2))
            bam_seq2.extend((s0 + 3, s0 + 4 if s0 < 12 else s0 + 3))
        for v in bam_seq2[:-2]:
            prim2.addVertex(v)
        prim2.closePrimitive()
        prim2.setEnds(ends2)
        g2 = Geom(vd)
        g2.addPrimitive(prim2)
        node2 = GeomNode('poc-mspacked')
        node2.addGeom(g2)
        place(NodePath(node2), 1, 0)
        prim2 = None
        vd = GeomVertexData('poc-msni2', fmt, Geom.UHStatic)
        pv, pn, pc, pt = writers(vd)
        groups = []
        for mx in (-0.5, 0.5):
            for mz in (-0.5, 0.5):
                grp = []
                for i in (0, 2, 1, 3):
                    grp.append(((POS[i][0] * 0.5 + mx, 0,
                                 POS[i][2] * 0.5 + mz), UV[i], COL[i]))
                groups.append(grp)
        flat = []
        for gi, grp in enumerate(groups):
            if gi:
                flat.append(groups[gi - 1][-1])
                flat.append(grp[0])
            flat.extend(grp)
        # (non-indexed control removed; proven correct in earlier runs)

        # (2,0) packed-color indexed triangles (NT_packed_dabc).
        vd = GeomVertexData('poc-packed', self._packed_format(),
                            Geom.UHStatic)
        pv, pn, pc, pt = writers(vd)
        for i in range(4):
            emit(pv, pn, pc, pt, POS[i], UV[i], COL[i])
        prim = GeomTriangles(Geom.UHStatic)
        prim.setIndexType(GeomPrimitive.NT_uint16)
        prim.addVertices(0, 2, 1)
        prim.addVertices(1, 2, 3)
        prim.closePrimitive()
        g = Geom(vd)
        g.addPrimitive(prim)
        node = GeomNode('poc-packed')
        node.addGeom(g)
        place(NodePath(node), 2, 0)

        # (3,0) packed-color + textured, indexed tristrip card order
        # [0,1,3,2] (real BAM texture-card order).
        vd = GeomVertexData('poc-card', self._packed_format(),
                            Geom.UHStatic)
        pv, pn, pc, pt = writers(vd)
        for i in (0, 2, 1, 3):  # emission TL,BL,TR,BR
            emit(pv, pn, pc, pt, POS[i], UV[i], COL[i])
        prim = GeomTristrips(Geom.UHStatic)
        prim.setIndexType(GeomPrimitive.NT_uint16)
        prim.addVertex(0); prim.addVertex(1); prim.addVertex(2); prim.addVertex(3)
        prim.closePrimitive()
        g = Geom(vd)
        g.addPrimitive(prim)
        node = GeomNode('poc-card')
        node.addGeom(g)
        np = place(NodePath(node), 3, 0)
        np.setTexture(quad_tex)
        np.setColorOff()

        # Row 1: mipmapped luminance / NPOT / luminance-alpha textures.
        def mip_tex(name, tex):
            tex.setMinfilter(Texture.FTLinearMipmapLinear)
            if hasattr(tex, 'setAutoMipmap'):
                tex.setAutoMipmap(True)
            return tex

        lum_mip = _tex_lum('poc-lum-mip', 128,
                           lambda x, y, s: (int(255 * x / (s - 1)),))
        np = _place(root, 'indexed', 0, 1)
        np.setTexture(mip_tex('x', lum_mip))
        np.setColorOff()
        np.setLightOff()

        npot = _tex_rgba('poc-npot', 128, _quadrants)  # placeholder replaced below
        # Rebuild NPOT 100x60 manually.
        tex = Texture('poc-npot100')
        tex.setup2dTexture(100, 60, Texture.TUnsignedByte, Texture.FRgba)
        data = bytearray(100 * 60 * 4)
        for y in range(60):
            for x in range(100):
                quad = (x >= 50, y >= 30)
                vals = {(0, 0): (255, 0, 0, 255),
                        (1, 0): (0, 255, 0, 255),
                        (0, 1): (0, 0, 255, 255),
                        (1, 1): (255, 255, 0, 255)}[quad]
                i = (y * 100 + x) * 4
                data[i:i + 4] = bytes(vals)
        tex.setRamImage(bytes(data))
        tex.setWrapU(Texture.WMClamp)
        tex.setWrapV(Texture.WMClamp)
        np = _place(root, 'indexed', 1, 1)
        np.setTexture(mip_tex('x', tex))
        np.setColorOff()
        np.setTransparency(TransparencyAttrib.MNone)
        np.setLightOff()

        la_mip = _tex_lum('poc-la-mip', 128,
                          lambda x, y, s: (int(255 * x / (s - 1)),
                                           255 if y < s // 2 else 0),
                          alpha2=True)
        np = _place(root, 'indexed', 2, 1)
        np.setTexture(mip_tex('x', la_mip))
        np.setColorOff()
        np.setTransparency(TransparencyAttrib.MAlpha)
        np.setLightOff()

        # (3,1) terrain-like: RGB image + separate luminance alpha stage.
        st2 = TextureStage('poc-terrain-alpha')
        lum_alpha = _tex_lum('poc-terrain-lum', 128,
                             lambda x, y, s: (255 if (x + y) % 64 < 32
                                              else 0,))
        np = _place(root, 'indexed', 3, 1)
        np.setTexture(quad_tex, 1)
        np.setTexture(st2, lum_alpha)
        np.setColorOff()
        np.setTransparency(TransparencyAttrib.MNone)
        np.setLightOff()

        # Row 2: solid frameColor DirectButtons (skin swatch replica):
        # 2x2 grid of solid tints, plus a textured button (checker).
        from direct.gui.DirectGui import DirectButton
        checker = _tex_rgba('poc-sw-checker', 64, _checker)
        tints = [(0.98, 0.80, 0.65, 1), (0.85, 0.62, 0.42, 1),
                 (0.62, 0.40, 0.24, 1), (0.40, 0.24, 0.13, 1)]
        for idx, tint in enumerate(tints):
            cx = COLS[0] + (-CW * 0.5 if idx % 2 == 0 else CW * 0.5)
            cz = ROWS[2] + (CH * 0.5 if idx < 2 else -CH * 0.5)
            DirectButton(parent=root, relief=None, frameColor=tint,
                         frameSize=(-CW, CW, -CH, CH),
                         pos=(cx, 0, cz))
        np = _place(root, 'indexed', 1, 2)
        np.setTexture(checker)
        np.setColorOff()
        np.setLightOff()
        DirectButton(parent=root, relief=None, frameColor=(1, 0, 0, 1),
                     frameSize=(-CW, CW, -CH, CH),
                     pos=(COLS[2], 0, ROWS[2]))
        DirectButton(parent=root, relief=None,
                     frameColor=(0.2, 0.4, 0.9, 1),
                     frameSize=(-CW, CW, -CH, CH),
                     pos=(COLS[3], 0, ROWS[2]))

        # Row 3: lit cases (game geometry is lit): indexed quad WITH
        # lights on (default ambient+directional from helper light),
        # and a packed-color lit quad.
        self.setBackgroundColor(1, 0, 1, 1)
        from panda3d.core import DirectionalLight, AmbientLight, LightAttrib
        dl = DirectionalLight('poc-dir')
        dl.setColor((1, 1, 1, 1))
        dl_np = NodePath(dl)
        dl_np.setPos(1, -2, 3)
        dl_np.lookAt(0, 0, 0)
        root.attachNewNode(dl_np.node()).setLight(dl_np)
        al = AmbientLight('poc-amb')
        al.setColor((0.5, 0.5, 0.5, 1))
        al_np = NodePath(al)
        root.attachNewNode(al_np.node()).setLight(al_np)
        np = _place(root, 'indexed', 0, 3)
        np.setTexture(quad_tex)
        np.setColorOff()
        # undo _place's lightOff for the lit cases:
        np.setAttrib(LightAttrib.make())
        np = _place(root, 'indexed', 1, 3)
        np.setTexture(quad_tex)
        np.setColorOff()
        np.setAttrib(LightAttrib.make())
        np.setTwoSided(True)
        # packed lit:
        vd = GeomVertexData('poc-packed-lit', self._packed_format(),
                            Geom.UHStatic)
        pv, pn, pc, pt = writers(vd)
        for i in range(4):
            emit(pv, pn, pc, pt, POS[i], UV[i], COL[i])
        prim = GeomTriangles(Geom.UHStatic)
        prim.setIndexType(GeomPrimitive.NT_uint16)
        prim.addVertices(0, 2, 1)
        prim.addVertices(1, 2, 3)
        prim.closePrimitive()
        g = Geom(vd)
        g.addPrimitive(prim)
        node = GeomNode('poc-packed-lit')
        node.addGeom(g)
        np = place(NodePath(node), 2, 3)
        np.setTexture(quad_tex)
        np.setColorOff()
        # NOTE: place() setLightOff already; clear it for lit case.
        np.setAttrib(LightAttrib.make())
        # (3,3) two-sided lit packed tristrip card order:
        vd = GeomVertexData('poc-packed-lit2', self._packed_format(),
                            Geom.UHStatic)
        pv, pn, pc, pt = writers(vd)
        for i in (0, 2, 1, 3):  # emission TL,BL,TR,BR
            emit(pv, pn, pc, pt, POS[i], UV[i], COL[i])
        prim = GeomTristrips(Geom.UHStatic)
        prim.setIndexType(GeomPrimitive.NT_uint16)
        prim.addVertex(0); prim.addVertex(1); prim.addVertex(2); prim.addVertex(3)
        prim.closePrimitive()
        g = Geom(vd)
        g.addPrimitive(prim)
        node = GeomNode('poc-packed-lit2')
        node.addGeom(g)
        np = place(NodePath(node), 3, 3)
        np.setTexture(quad_tex)
        np.setColorOff()
        np.setTwoSided(True)
        np.setAttrib(LightAttrib.make())
        return root

    def _make_biggrid(self):
        from panda3d.core import GeomPrimitive

        def grid(n, index_type):
            fmt = GeomVertexFormat.getV3n3t2()
            vd = GeomVertexData('poc-big', fmt, Geom.UHStatic)
            pv = GeomVertexWriter(vd, 'vertex')
            pn = GeomVertexWriter(vd, 'normal')
            pt = GeomVertexWriter(vd, 'texcoord')
            for j in range(n):
                for i in range(n):
                    pv.addData3(-1 + 2.0 * i / (n - 1), 0,
                                -1 + 2.0 * j / (n - 1))
                    pn.addData3(0, -1, 0)
                    pt.addData2(i / (n - 1) * 40, j / (n - 1) * 40)
            prim = GeomTriangles(Geom.UHStatic)
            prim.setIndexType(index_type)
            for j in range(n - 1):
                for i in range(n - 1):
                    a = j * n + i
                    prim.addVertices(a, a + 1, a + n)
                    prim.addVertices(a + 1, a + n + 1, a + n)
            prim.closePrimitive()
            g = Geom(vd)
            g.addPrimitive(prim)
            node = GeomNode('poc-big')
            node.addGeom(g)
            return NodePath(node)

        checker = _tex_rgba('poc-big-checker', 64, _checker)
        checker.setWrapU(Texture.WMRepeat)
        checker.setWrapV(Texture.WMRepeat)
        root = NodePath('poc-biggrid')
        root.reparentTo(self.aspect2d)
        top = grid(280, GeomPrimitive.NT_uint32)  # 78,400 verts
        top.reparentTo(root)
        top.setPos(0, 0, 0.5)
        top.setScale(1.75, 1, 0.48)
        top.setTexture(checker)
        top.setColorOff()
        top.setLightOff()
        # Bottom control: two 200x200 uint16 halves (40,000 verts each).
        for k, xoff in enumerate((-0.875, 0.875)):
            half = grid(200, GeomPrimitive.NT_uint16)
            half.reparentTo(root)
            half.setPos(xoff, 0, -0.5)
            half.setScale(0.875, 1, 0.48)
            half.setTexture(checker)
            half.setColorOff()
            half.setLightOff()
        return root

    def _timer(self, task):
        t = task.time
        if t > 1.5 and not getattr(self, '_shot_done', False):
            self._shot_done = True
            self._shoot()
        if t > 2.5 and not getattr(self, '_grid2', False):
            self._grid2 = True
            self._grid_root.hide()
            self._biggrid.show()
        if t > 4.0 and not getattr(self, '_shot2_done', False):
            self._shot2_done = True
            out2 = self._out_path.replace('.png', '-big.png')
            try:
                print('POC_RENDER_TEST_SAVED2 ok=%r path=%s'
                      % (self.win.saveScreenshot(out2), out2), flush=True)
            except Exception as exc:
                print('POC_RENDER_TEST_SHOT2_ERROR %r' % (exc,), flush=True)
        if t > 5.0 and not getattr(self, '_grid3', False):
            self._grid3 = True
            self._biggrid.hide()
            self._scene3.show()
        if t > 6.5 and not getattr(self, '_shot3_done', False):
            self._shot3_done = True
            out3 = self._out_path.replace('.png', '-real.png')
            try:
                print('POC_RENDER_TEST_SAVED3 ok=%r path=%s'
                      % (self.win.saveScreenshot(out3), out3), flush=True)
            except Exception as exc:
                print('POC_RENDER_TEST_SHOT3_ERROR %r' % (exc,), flush=True)
        if t > 7.2 and not getattr(self, '_raw_done', False):
            self._raw_done = True
            try:
                self._raw_gl_test()
            except Exception as exc:
                print('POC_RAW_GL_FAIL %r' % (exc,), flush=True)
        if t > 8.0:
            self._exit()
        return task.cont

    def _raw_gl_test(self):
        """Raw GLES2 strip draw bypassing Panda (driver-vs-engine split).

        Two quads as ONE indexed strip with degenerate join:
        indices [0,1,2,3, 3,4, 4,5,6,7], vertex colors RGBY per quad.
        Clears magenta, draws, screenshot to render-test-raw.png.
        """
        import sys
        import types as _types
        # Frozen Android CPython lacks _sysconfigdata__android_*;
        # ctypes imports it at module load. Stub it (we only need
        # CDLL by soname, no find_library/config queries).
        _stub_name = '_sysconfigdata__android_x86_64-linux-android'
        if _stub_name not in sys.modules:
            _stub = _types.ModuleType(_stub_name)
            _stub.BUILD_GNU_TYPE = 'x86_64-linux-android'
            _stub.HOST_GNU_TYPE = 'x86_64-linux-android'
            _stub.PLATFORM = 'android'
            sys.modules[_stub_name] = _stub
        import ctypes
        gl = ctypes.CDLL('libGLESv2.so')
        GL_ARRAY_BUFFER = 0x8892
        GL_ELEMENT_ARRAY_BUFFER = 0x8893
        GL_STATIC_DRAW = 0x88E4
        GL_TRIANGLE_STRIP = 0x0005
        GL_UNSIGNED_SHORT = 0x1403
        GL_FLOAT = 0x1406
        GL_VERTEX_SHADER = 0x8B31
        GL_FRAGMENT_SHADER = 0x8B20
        GL_COMPILE_STATUS = 0x8B81
        GL_LINK_STATUS = 0x8B82
        GL_COLOR_BUFFER_BIT = 0x4000
        GL_TRIANGLES = 0x0004

        def cbuf(vals, fmt):
            arr = (fmt * len(vals))(*vals)
            return ctypes.cast(arr, ctypes.c_void_p), arr

        # verts: pos xyz + color rgb, 8 verts (2 quads side by side)
        verts = []
        for ox in (-0.8, 0.0):
            quad = [(-0.7, 0.4, 1, 0, 0), (0.7, 0.4, 0, 1, 0),
                    (-0.7, -0.4, 0, 0, 1), (0.7, -0.4, 1, 1, 0)]
            for (x, y, r, g, b) in quad:
                verts.extend((x + ox + 0.4, y, 0.0, float(r), float(g),
                              float(b)))
        idx = [0, 1, 2, 3, 3, 4, 4, 5, 6, 7]
        idx2 = [0, 1, 2, 2, 1, 3]  # same quad0 as GL_TRIANGLES control

        vs_src = b'attribute vec4 p; attribute vec4 c; varying vec4 vc; void main(){vc=c; gl_Position=p;}'
        fs_src = b'precision mediump float; varying vec4 vc; void main(){gl_FragColor=vc;}'
        gl.glCreateShader.restype = ctypes.c_uint
        gl.glCreateShader.argtypes = [ctypes.c_uint]
        gl.glGenBuffers.argtypes = [ctypes.c_int, ctypes.c_void_p]
        gl.glBindBuffer.argtypes = [ctypes.c_uint, ctypes.c_uint]
        gl.glBufferData.argtypes = [ctypes.c_uint, ctypes.c_size_t,
                                    ctypes.c_void_p, ctypes.c_uint]
        gl.glVertexAttribPointer.argtypes = [ctypes.c_uint, ctypes.c_int,
                                             ctypes.c_uint, ctypes.c_ubyte,
                                             ctypes.c_size_t, ctypes.c_void_p]
        gl.glEnableVertexAttribArray.argtypes = [ctypes.c_uint]
        gl.glDrawElements.argtypes = [ctypes.c_uint, ctypes.c_int,
                                      ctypes.c_uint, ctypes.c_void_p]
        gl.glClearColor.argtypes = [ctypes.c_float] * 4
        gl.glGetAttribLocation.restype = ctypes.c_int
        gl.glGetAttribLocation.argtypes = [ctypes.c_uint, ctypes.c_char_p]

        def shader(typ, src):
            sh = gl.glCreateShader(typ)
            arr = (ctypes.c_char_p * 1)(src)
            gl.glShaderSource(sh, 1, arr, None)
            gl.glCompileShader(sh)
            ok = ctypes.c_int(0)
            gl.glGetShaderiv(sh, GL_COMPILE_STATUS, ctypes.byref(ok))
            print('POC_RAW_GL shader compile ok=%d' % ok.value, flush=True)
            return sh

        prog = gl.glCreateProgram()
        gl.glAttachShader(prog, shader(GL_VERTEX_SHADER, vs_src))
        gl.glAttachShader(prog, shader(GL_FRAGMENT_SHADER, fs_src))
        gl.glLinkProgram(prog)
        ok = ctypes.c_int(0)
        gl.glGetProgramiv(prog, GL_LINK_STATUS, ctypes.byref(ok))
        print('POC_RAW_GL link ok=%d' % ok.value, flush=True)
        gl.glUseProgram(prog)
        loc_p = gl.glGetAttribLocation(prog, b'p')
        loc_c = gl.glGetAttribLocation(prog, b'c')
        print('POC_RAW_GL locs p=%d c=%d' % (loc_p, loc_c), flush=True)

        buf = ctypes.c_uint(0)
        gl.glGenBuffers(1, ctypes.byref(buf))
        gl.glBindBuffer(GL_ARRAY_BUFFER, buf)
        _p, _arr = cbuf(verts, ctypes.c_float)
        gl.glBufferData(GL_ARRAY_BUFFER, _arr._length_ * 4, _p,
                        GL_STATIC_DRAW)
        ibuf = ctypes.c_uint(0)
        gl.glGenBuffers(1, ctypes.byref(ibuf))
        gl.glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, ibuf)
        _ip, _iarr = cbuf(idx, ctypes.c_uint16)
        gl.glBufferData(GL_ELEMENT_ARRAY_BUFFER, _iarr._length_ * 2, _ip,
                        GL_STATIC_DRAW)
        stride = 6 * 4
        gl.glVertexAttribPointer(loc_p, 3, GL_FLOAT, 0, stride, None)
        gl.glEnableVertexAttribArray(loc_p)
        gl.glVertexAttribPointer(loc_c, 3, GL_FLOAT, 0, stride,
                                 ctypes.c_void_p(12))
        gl.glEnableVertexAttribArray(loc_c)
        gl.glClearColor(1.0, 0.0, 1.0, 1.0)
        gl.glClear(GL_COLOR_BUFFER_BIT)
        # left half: indexed strip with degenerate join (both quads)
        gl.glDrawElements(GL_TRIANGLE_STRIP, len(idx), GL_UNSIGNED_SHORT,
                          None)
        err = gl.glGetError()
        print('POC_RAW_GL strip draw err=0x%x' % err, flush=True)
        # right half control later in same image is not possible; the
        # screenshot after this draw IS the test.
        out = self._out_path.replace('.png', '-raw.png')
        print('POC_RAW_GL saved=%r path=%s'
              % (self.win.saveScreenshot(out), out), flush=True)

    def _default_out(self):
        base_dir = os.environ.get('POC_ANDROID_FILES_DIR')
        if not base_dir:
            # Frozen __main__ has no __file__; fall back to cwd.
            base_dir = os.getcwd()
        return os.path.join(base_dir, 'render-test.png')

    def _shoot(self):
        try:
            ok = self.win.saveScreenshot(self._out_path)
            print('POC_RENDER_TEST_SAVED ok=%r path=%s'
                  % (ok, self._out_path), flush=True)
        except Exception as exc:
            print('POC_RENDER_TEST_SHOT_ERROR %r' % (exc,), flush=True)

    def _exit(self):
        print('POC_RENDER_TEST_DONE', flush=True)
        sys.exit(0)


RenderTest().run()
