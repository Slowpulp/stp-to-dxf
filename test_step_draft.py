"""Exercise the portable Skill from an empty working directory."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

import ezdxf
from ezdxf.lldxf.const import VSF_LOCK_ZOOM
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer


SCRIPT = (Path(__file__).resolve().parent / "skills"
          / "stp-to-dxf" / "scripts" / "step_draft.py")


class PortableDrawing(unittest.TestCase):
    def test_drawing(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            axis = gp_Ax2(gp_Pnt(15, 25, -1), gp_Dir(0, 0, 1))
            box = BRepPrimAPI_MakeBox(90.25, 60, 8).Shape()
            tool = BRepPrimAPI_MakeCylinder(axis, 4, 10).Shape()
            writer = STEPControl_Writer()
            self.assertEqual(writer.Transfer(BRepAlgoAPI_Cut(box, tool).Shape(),
                                            STEPControl_AsIs), IFSelect_RetDone)
            source = work / "plate.STEP"
            self.assertEqual(writer.Write(str(source)), IFSelect_RetDone)

            def run(src, out, *args, code=0):
                cmd = [sys.executable, "-E", "-s", "-X", "utf8", str(SCRIPT),
                       src, "--out", out, *args]
                result = subprocess.run(cmd, cwd=work, capture_output=True, timeout=90)
                self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
                return json.loads((work / out / "manifest.json").read_text("utf8"))

            row, = run(source.name, "single", "--preview")
            self.assertEqual(row["frame_mm"], [90.25, 60, 8])
            self.assertTrue((work / "single/plate.png").is_file())
            drawing = work / "single/plate.dxf"
            doc = ezdxf.readfile(drawing)
            model = doc.modelspace()
            circle, = model.query('CIRCLE[layer=="PART"]')
            self.assertAlmostEqual(circle.dxf.radius, 4)
            self.assertEqual(len(model.query("DIMENSION")), 3)
            frame, = model.query("INSERT")
            self.assertEqual(frame.get_attrib_text("PROJECTION"), "FIRST ANGLE")
            vp, = doc.layouts.get("A3").query('VIEWPORT[layer=="PAPER"]')
            self.assertTrue(vp.dxf.flags & VSF_LOCK_ZOOM)
            original = drawing.read_bytes()
            run(source.name, "single", code=2)
            self.assertEqual(original, drawing.read_bytes())

            with ZipFile(work / "parts.zip", "w") as package:
                package.write(source, "甲/板.stp")
                package.writestr("invalid.step", b"bad input")
                package.write(source, "乙/板.STEP")
            rows = run("parts.zip", "batch", "--projection", "third", "--paper", "A4",
                       "--right", "1", "0", "0", "--up", "0", "0", "1", code=1)
            self.assertEqual([r["output"] for r in rows], ["板.dxf", None, "板__2.dxf"])
            self.assertEqual([r["status"] for r in rows], ["review", "error", "review"])
            self.assertEqual(rows[2]["frame_mm"], [90.25, 8, 60])
            doc = ezdxf.readfile(work / "batch/板__2.dxf")
            frame, = doc.modelspace().query("INSERT")
            self.assertEqual(frame.get_attrib_text("PROJECTION"), "THIRD ANGLE")
            self.assertEqual(frame.get_attrib_text("MODEL"), "板")
            self.assertEqual(frame.get_attrib_text("PAPER"), "A4 / mm")


if __name__ == "__main__":
    unittest.main()
