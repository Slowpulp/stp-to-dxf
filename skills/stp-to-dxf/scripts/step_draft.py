"""Create review-only engineering sheets from STEP. No project files are imported."""
import argparse
from collections import defaultdict
import json
from math import atan2, degrees, tau
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile, is_zipfile


def sources(src):
    if src.is_dir():
        for path in sorted(src.rglob("*")):
            if path.is_file() and path.suffix.lower() in (".stp", ".step"):
                yield path.relative_to(src).as_posix(), path, None
    elif src.suffix.lower() in (".stp", ".step"):
        yield src.name, src, None
    elif is_zipfile(src):
        with ZipFile(src) as z:
            for item in z.infolist():
                if not item.is_dir() and item.filename.lower().endswith((".stp", ".step")):
                    yield item.filename, z, item
    else:
        raise ValueError("Expected STEP, directory, or ZIP")


def batch(args):
    src, out = args.source.resolve(strict=True), args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    rows, used = [], set()
    for label, container, member in sources(src):
        stem = Path(label.replace(chr(92), "/")).stem
        stem = re.sub(r'[^\w.()+ -]', "_", stem).strip(" .")[:100] or "model"
        if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM\d|LPT\d)(\..*)?", stem):
            stem = "_" + stem
        name, serial = stem, 1
        while name.casefold() in used:
            serial += 1
            name = f"{stem}__{serial}"
        used.add(name.casefold())
        row = {"source": label, "output": name+".dxf"}
        try:
            with tempfile.TemporaryDirectory(prefix="step_draft_") as temp:
                work = Path(temp)
                # Never extract an archive member using its original path.
                with (work/"input.step").open("xb") as target:
                    with (container.open(member) if member else container.open("rb")) as f:
                        shutil.copyfileobj(f, target)
                params = dict(name=stem, projection=args.projection, paper=args.paper,
                              right=args.right, up=args.up, preview=args.preview)
                worker = subprocess.run(
                    [sys.executable, "-E", "-s", "-X", "utf8", str(Path(__file__).resolve()),
                     "--worker", json.dumps(params)], cwd=work, timeout=args.timeout,
                    capture_output=True, encoding="utf8", errors="replace")
                if worker.returncode:
                    errors = worker.stderr.strip().splitlines()
                    raise RuntimeError(errors[-1][:500] if errors else
                                       f"CAD worker exit {worker.returncode}")
                info = json.loads((work/"info.json").read_text("utf8"))
                for ext in (".dxf", ".png") if args.preview else (".dxf",):
                    with (out/(name+ext)).open("xb") as f:
                        f.write((work/("sheet"+ext)).read_bytes())
                row.update(info, status="review")
        except subprocess.TimeoutExpired:
            row.update(status="error", output=None, error=f"Timeout after {args.timeout}s")
        except Exception as exc:
            row.update(status="error", output=None, error=str(exc))
        rows.append(row)
        print(row["status"], label, "->", row["output"] or row["error"], flush=True)
        (out/"manifest.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), "utf8")
    if not rows:
        raise ValueError("No .stp or .step files found")
    return int(any(r["status"] == "error" for r in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="New, non-existing directory")
    parser.add_argument("--paper", choices=["A4", "A3", "A2", "A1", "A0"], default="A3")
    parser.add_argument("--projection", choices=["first", "third"], default="first")
    parser.add_argument("--right", nargs=3, type=float, help="Front view right direction in STEP axes")
    parser.add_argument("--up", nargs=3, type=float, help="Front view up direction in STEP axes")
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--timeout", type=int, default=240, help="Seconds per input")
    args = parser.parse_args()
    if bool(args.right) != bool(args.up) or args.timeout <= 0:
        parser.error("Provide both --right and --up or neither, and a positive timeout")
    try:
        return batch(args)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__" and sys.argv[1:2] != ["--worker"]:
    sys.exit(main())

import numpy as np
import ezdxf
from ezdxf.enums import TextEntityAlignment as Align
from ezdxf.lldxf.const import VSF_LOCK_ZOOM
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.gp import gp_Trsf
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Ellipse, GeomAbs_BSplineCurve
from OCP.TColStd import TColStd_SequenceOfAsciiString as Seq
from OCP.TopAbs import TopAbs_FACE
from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopAbs import TopAbs_EDGE, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box
from OCP.BRepLib import BRepLib
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.gp import gp_Ax2, gp_Pnt, gp_Dir
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
from OCP.HLRAlgo import HLRAlgo_Projector

def parts(s,t):
    exp = TopExp_Explorer(s,t)
    while exp.More():
        yield exp.Current()
        exp.Next()

def bounds(s):
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(s,b,False,False)
    return np.array(b.Get()).reshape(2,3)

def project(s, right, up, hidden=False):
    axis = gp_Ax2(gp_Pnt(), gp_Dir(*np.cross(right,up)), gp_Dir(*right))
    alg = HLRBRep_Algo()
    alg.Add(s)
    alg.Projector(HLRAlgo_Projector(axis))
    alg.Update()
    alg.Hide()
    h = HLRBRep_HLRToShape(alg)
    def paths(groups):
        for group in groups:
            if group.IsNull():
                continue
            BRepLib.BuildCurves3d_s(group)
            for edge in parts(group,TopAbs_EDGE):
                curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
                sample = GCPnts_QuasiUniformDeflection(curve,0.006)
                if not sample.IsDone():
                    raise ValueError("Curve sampling failed")
                points = np.array([sample.Value(i).Coord()[:2] for i in range(1,sample.NbPoints()+1)])
                # Retain the OCC curve for native DXF circles, arcs and ellipses.
                yield points, curve
    vis = list(paths([h.VCompound(),h.OutLineVCompound(),h.Rg1LineVCompound()]))
    hid = list(paths([h.HCompound(),h.OutLineHCompound()])) if hidden else []
    return vis,hid


class Edges:
    def __init__(self, layout):
        self.m = layout
        self.seen = set()
        self.arcs = defaultdict(list)

    def poly(self, pts, attrs, curve=None, origin=None, scale=None):
        if len(pts) < 2:
            return
        # OCC also emits straight projected edges as degree-one B-splines.
        t = pts[:, np.argmax(np.ptp(pts, axis=0))]
        a, b = pts[t.argmin()], pts[t.argmax()]
        dx, dy = b-a
        size = np.linalg.norm(b-a)
        if size < 1e-5:
            return
        if np.max(np.abs((pts-a) @ np.array([-dy, dx]))) / size < 1e-6:
            key = tuple(np.round([*a, *b], 5))
            if key not in self.seen:
                self.m.add_line(a, b, dxfattribs=attrs)
                self.seen.add(key)
            return
        if curve and curve.GetType() == GeomAbs_BSplineCurve and curve.Degree() > 1:
            bs = curve.BSpline().Copy()
            bs.Segment(curve.FirstParameter(), curve.LastParameter())
            poles = [(*((np.array(bs.Pole(n).Coord()[:2])*scale) + origin), 0.)
                     for n in range(1, bs.NbPoles()+1)]
            knots = [v for n in range(1, bs.NbKnots()+1) for v in [bs.Knot(n)]*bs.Multiplicity(n)]
            weights = [bs.Weight(n) for n in range(1, bs.NbPoles()+1)]
            self.m.add_rational_spline(poles, weights, bs.Degree(), knots, dxfattribs=attrs)
        else:
            self.m.add_lwpolyline(pts, dxfattribs=attrs)

    def conic(self, curve, origin, scale, pts, attrs):
        circular = curve.GetType() == GeomAbs_Circle
        con = curve.Circle() if circular else curve.Ellipse()
        center = np.array(con.Location().Coord()[:2])*scale + origin
        radius = (con.Radius() if circular else con.MajorRadius())*scale
        ratio = 1 if circular else con.MinorRadius()/con.MajorRadius()
        if ratio < 1.e-6:
            self.poly(pts, attrs)
            return
        start, end = curve.FirstParameter(), curve.LastParameter()
        if con.Axis().Direction().Z() < 0:
            start, end = -end, -start
        axis = np.array(con.XAxis().Direction().Coord()[:2])
        full = abs(end - start - tau) < 1.e-7
        if ratio > 1-1.e-9:
            rot = atan2(axis[1], axis[0])
            key = tuple(np.round([*center, radius], 6))
            a = round(degrees(rot+start), 6) % 360
            b = a + (360 if full else round(degrees(end-start), 6))
            self.arcs[key].append((a, b, attrs))
        else:
            self.m.add_ellipse(center, radius*axis, ratio, 0 if full else start % tau,
                               tau if full else end % tau, dxfattribs=attrs)

    def emit_arcs(self):
        # STEP holes can have split faces. Combine arcs only on the same
        # supporting circle and visibility layer, preserving slots and gaps.
        for (x, y, r), pieces in self.arcs.items():
            covered = set()
            for layer in dict.fromkeys(at["layer"] for _, _, at in pieces):
                intervals = []
                for a, b, at in pieces:
                    if at["layer"] != layer or b-a < 1.e-6:
                        continue
                    attrs = at
                    intervals.append((a, min(b, 360)))
                    if b > 360:
                        intervals.append((0., b-360))
                merged = []
                for a, b in sorted(intervals):
                    if merged and a <= merged[-1][1] + .00001:
                        merged[-1][1] = max(merged[-1][1], b)
                    else:
                        merged.append([a, b])
                if len(merged)>1 and merged[0][0]==0 and merged[-1][1]==360:
                    first = merged.pop(0)
                    merged[-1][1] = first[1]+360
                for a, b in merged:
                    if b-a >= 359.99999:
                        self.m.add_circle((x, y), r, dxfattribs=attrs)
                        break
                    if (a, b) not in covered:
                        self.m.add_arc((x, y), r, a, b % 360, dxfattribs=attrs)
                        covered.add((a, b))
                else:
                    continue
                break  # full visible circle also occludes coincident hidden edges

    def draw(self, pair, center, layer, den, factor=1.):
        v, h = pair
        lo, hi = extents(pair)
        offset = center*den - (lo+hi)*factor/2
        for group, kind in ((v, layer), (h, "HIDDEN")):
            attrs = {"layer": kind}
            if kind == "HIDDEN":
                attrs["ltscale"] = den
            for samples, curve in group:
                pts = samples*factor + offset
                if curve.GetType() in (GeomAbs_Circle, GeomAbs_Ellipse):
                    self.conic(curve, offset, factor, pts, attrs)
                else:
                    self.poly(pts, attrs, curve, offset, factor)


def extents(pair):
    if not pair[0]:
        raise ValueError("Empty visible projection")
    points = np.vstack([p for p, _ in pair[0]])
    return points.min(0), points.max(0)


def read_model():
    reader = STEPControl_Reader()
    if reader.ReadFile("input.step") != IFSelect_RetDone:
        raise ValueError("STEP import failed")
    lengths = Seq()
    reader.FileUnits(lengths, Seq(), Seq())
    names = [lengths.Value(i).ToCString() for i in range(1, lengths.Length()+1)]
    if not any(names):
        raise ValueError("No explicit STEP length unit found, inspect source")
    reader.SetSystemLengthUnit(1.0)  # one working unit is 1 mm
    roots = reader.NbRootsForTransfer()
    if not roots or reader.TransferRoots() != roots:
        raise ValueError("Missing STEP roots or incomplete transfer")
    s = reader.OneShape()
    if s.IsNull() or not BRepCheck_Analyzer(s).IsValid():
        raise ValueError("Invalid B-rep, inspect or repair a copy")
    if not any(True for _ in parts(s, TopAbs_FACE)):
        raise ValueError("Wire-only data requires a different drawing method")
    return s, names, sum(1 for _ in parts(s, TopAbs_SOLID))


def orientation(s, opt):
    low, high = bounds(s)
    if opt["right"] is None:
        order = np.argsort(-(high-low), kind="stable")
        right, up = np.eye(3)[order[:2]]
    else:
        right, up = np.array([opt["right"], opt["up"]], dtype=float)
        if not np.isfinite([right, up]).all() or min(map(np.linalg.norm, (right, up))) < 1e-9:
            raise ValueError("Invalid view axes")
        right /= np.linalg.norm(right)
        up /= np.linalg.norm(up)
        if abs(right@up) > 1e-8:
            raise ValueError("View axes must be perpendicular")
    normal = np.cross(right, up)
    transform = gp_Trsf()
    transform.SetValues(*np.column_stack(([right, up, normal], np.zeros(3))).ravel())
    local = BRepBuilderAPI_Transform(s, transform, True).Shape()
    lo, hi = bounds(local)
    size = hi-lo
    if min(size) < 1e-5:
        raise ValueError("Zero thickness or degenerate projection, inspect model")
    return right, up, normal, size


def drawing(opt):
    s, names, solids = read_model()
    r, u, n, size = orientation(s, opt)
    first = opt["projection"] == "first"
    views = [project(s, r, u, True), project(s, r, -n, True),
             project(s, n if first else -n, u, True), project(s, r-n, 2*u-r-n)]
    x, y, z = size
    for pair, expected in zip(views, [(x,y), (x,z), (z,y)]):
        lo, hi = extents(pair)
        if not np.allclose(hi-lo, expected, atol=.04, rtol=1e-6):
            raise ValueError(f"HLR span {hi-lo} disagrees with model {expected}")
    width, height = {"A4": (297,210), "A3": (420,297), "A2": (594,420),
                     "A1": (841,594), "A0": (1189,841)}[opt["paper"]]
    # Space for outside dimensions, title strip and a separate isometric.
    avail_x, avail_y = width-72, height-95
    scales = sorted({m*10.**i for i in range(-5,9) for m in (1,2,2.5,4,5)})
    den = next((q for q in scales if x/q+max(z/q,55) <= avail_x and
                y/q+max(z/q,40) <= avail_y), None)
    if not den:
        raise ValueError("No usable sheet scale")
    left = x/den + (avail_x-x/den-max(z/den,55))*.55
    front = y/den + (avail_y-y/den-max(z/den,40))*.55
    cx, sx = 29+left/2, 29+left+26+(avail_x-left)/2
    fy = height-21-front/2 if first else 46+front/2
    ty = 46+(avail_y-front)/2 if first else height-21-(avail_y-front)/2
    iso_lo, iso_hi = extents(views[3])
    iso_den = next(q for q in scales if np.all((iso_hi-iso_lo)/q <=
                   [avail_x-left, avail_y-front-8]))
    doc = ezdxf.new("R2010", units=4)
    doc.header["$MEASUREMENT"] = 1
    doc.header["$PSLTSCALE"] = 0  # dash lengths are already scaled for this viewport
    doc.header["$DIMASSOC"] = 1
    doc.linetypes.add("SD_DASH", pattern=[3,2,-1])
    for layer, color, weight in [("PART",7,25), ("ISO",7,18), ("HIDDEN",8,13), ("DIM",5,15),
                                 ("FRAME",7,20), ("LABEL",7,18), ("PAPER",8,9)]:
        doc.layers.add(layer, color=color, lineweight=weight, plot=layer!="PAPER",
                       linetype="SD_DASH" if layer=="HIDDEN" else "Continuous")
    model = doc.modelspace()
    model.dxf.extmin = doc.header["$EXTMIN"] = (0,0,0)
    model.dxf.extmax = doc.header["$EXTMAX"] = (width*den,height*den,0)
    model.dxf.limmax = (width*den,height*den)
    doc.set_modelspace_vport(height=max(height*1.19, width*.8)*den,
                            center=(width*den/2,height*den/2))
    layout = doc.layout()
    doc.layouts.rename(layout.name, opt["paper"])
    layout.page_setup((width,height), margins=(0,0,0,0), scale=(1,1))
    vp = layout.add_viewport((width/2,height/2), (width,height),
                             (width*den/2,height*den/2), height*den, dxfattribs={"layer":"PAPER"})
    vp.dxf.flags |= VSF_LOCK_ZOOM
    edges = Edges(model)
    for pair, center in zip(views[:3], [(cx,fy),(cx,ty),(sx,fy)]):
        edges.draw(pair, np.array(center), "PART", den)
    edges.draw(views[3], np.array([sx,ty+4]), "ISO", den, den/iso_den)
    edges.emit_arcs()
    ds = doc.dimstyles.new("SD_MM", dxfattribs=dict(
        dimscale=den, dimlfac=1., dimtxt=2.5, dimtad=1, dimexe=1.6, dimexo=.7,
        dimasz=2.4, dimgap=1., dimrnd=.01, dimzin=8, dimdec=2, dimdsep=46, dimlunit=2))
    ds.set_arrows(blk="")
    ds.copy_to_header(doc)

    def dimension(a, b, base, angle):
        dim = model.add_linear_dim(base=base, p1=a, p2=b, angle=angle, dimstyle="SD_MM",
                                   dxfattribs={"layer":"DIM"})
        dim.render()
        for ent in dim.dimension.get_geometry_block():
            if ent.dxf.layer == "0":
                ent.dxf.layer = "DIM"

    # Place dimension origins at contour extrema rather than empty bounding corners.
    def overall(pair, center, axis, side):
        lo, hi = extents(pair)
        points = np.vstack([p for p, _ in pair[0]]) - (lo+hi)/2 + np.array(center)*den
        a, b = points[points[:,axis].argmin()].copy(), points[points[:,axis].argmax()].copy()
        a[axis], b[axis] = center[axis]*den + np.array([-1,1])*side/2
        edge = points[:,1-axis]
        base = a.copy()
        base[1-axis] = edge.min()-10*den if axis or not first else edge.max()+10*den
        dimension(a, b, base, axis*90)

    overall(views[0], (cx,fy), 0, x)
    overall(views[0], (cx,fy), 1, y)
    overall(views[1], (cx,ty), 1, z)

    def ratio(q):
        return f"1:{q:g}" if q>=1 else f"{1/q:g}:1"

    model.add_text("ISO  "+ratio(iso_den), height=2.5*den, dxfattribs={"layer":"LABEL"}
                   ).set_placement((sx*den, (ty-(iso_hi[1]-iso_lo[1])/(2*iso_den)-2)*den), align=Align.MIDDLE_CENTER)
    block = doc.blocks.new("SD_FRAME")
    block.units = 4
    block.add_lwpolyline([(7,7),(width-7,7),(width-7,height-7),(7,height-7)], close=True)
    block.add_line((7,30),(width-7,30))
    title_style = "Standard"
    if not opt["name"].isascii():
        from ezdxf.fonts import fonts
        for font in ("simhei.ttf", "NotoSansCJK-Regular.ttc", "NotoSansSC-VF.ttf", "simsun.ttc"):
            if fonts.find_font_face(font).filename.lower() == font.lower():
                title_style = doc.styles.add("SD_TITLE", font=font).dxf.name
                break
    fields = [("MODEL",opt["name"]), ("PAPER",opt["paper"]+" / mm"),
              ("SCALE",ratio(den)), ("PROJECTION",opt["projection"].upper()+" ANGLE"),
              ("STATUS","FOR REVIEW")]
    starts = [7,width-169,width-132,width-101,width-52,width-7]
    for j, (key, value) in enumerate(fields):
        start = starts[j]
        if j:
            block.add_line((start,7),(start,30))
        block.add_text(key, height=1.9).set_placement((start+3,24))
        h = min(3.1, (starts[j+1]-start-6)/(1.5*len(value)))
        block.add_attdef(key, (start+3,13), height=h,
                         dxfattribs={"prompt":key, "style":title_style if not j else "Standard"})
    model.add_blockref("SD_FRAME", (0,0), dxfattribs={"layer":"FRAME",
                       "xscale":den,"yscale":den,"zscale":den}).add_auto_attribs(dict(fields))
    doc.saveas("sheet.dxf")
    checked = ezdxf.readfile("sheet.dxf")
    audit = checked.audit()
    dims = checked.modelspace().query("DIMENSION")
    if audit.errors or audit.fixes or len(dims) != 3:
        raise ValueError("DXF audit or dimension count failed")
    for dim, expected in zip(dims, size):
        text = dim.get_geometry_block().query("MTEXT")[0].dxf.text
        if abs(dim.get_measurement()-expected)>.0001 or abs(float(text)-expected)>.00501:
            raise ValueError("Dimension mismatch")
    if opt["preview"]:
        from ezdxf.addons.drawing import Frontend, RenderContext, layout as page, pymupdf
        from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy
        from ezdxf.math import BoundingBox2d
        backend = pymupdf.PyMuPdfBackend()
        cfg = Configuration(background_policy=BackgroundPolicy.WHITE)
        Frontend(RenderContext(checked), backend, config=cfg).draw_layout(checked.modelspace())
        image = backend.get_pixmap_bytes(page.Page(width,height), dpi=100,
            settings=page.Settings(fit_page=False,scale=1/den),
            render_box=BoundingBox2d([(0,0),(width*den,height*den)]))
        Path("sheet.png").write_bytes(image)
    # Exercise the editable dimensions on the read-back copy only.
    for dim, expected in zip(dims, size):
        delta = (0, .27, 0) if dim.dxf.angle == 90 else (.27, 0, 0)
        dim.dxf.defpoint3 = dim.dxf.defpoint3 + delta
        dim.render()
        value = dim.get_geometry_block().query("MTEXT")[0].dxf.text
        if abs(float(value) - expected - .27) > .00501:
            raise ValueError("Dimension failed grip edit test")
    return dict(source_units=names, solids=solids, frame_mm=size.tolist(), right=r.tolist(),
                up=u.tolist(), paper=opt["paper"], projection=opt["projection"], scale=ratio(den),
                iso_scale=ratio(iso_den), scope="Three overall dimensions only. Review before use.")


if __name__ == "__main__":
    info = drawing(json.loads(sys.argv[2]))
    Path("info.json").write_text(json.dumps(info), "utf8")
