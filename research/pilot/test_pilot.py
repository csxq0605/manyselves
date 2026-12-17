import json
from pathlib import Path

from analysis import choose, pairing, rows, summarize
from benches import gray, smoke
from evaluate import candidate, run

DATA = Path(__file__).parent / "data"


def test_stop_and_fallback():
    assert choose(["compile", "fail", "pass"], False) == (1, 2, True)
    assert choose(["compile", "fail", "pass"], True) == (2, 3, True)
    assert choose(["empty", "fail", "fail"], True) == (0, 3, False)


def test_parse_formats():
    assert candidate("") == ("", None)
    assert candidate("""{'response': Response(code="dummy"), 'passed': False}""") == (
        "dummy",
        False,
    )
    assert candidate(json.dumps(dict(response="x code='dummy'", passed=True))) == ("dummy", True)


def test_collision_is_required():
    src = """module model (input [15:0] din,input[4:0] wad1,rad1,rad2,
    input wen1,ren1,ren2,clk,resetn, output [15:0] dout1,dout2,output collision);
    assign dout1=37; assign dout2=37;
    assign collision=(ren1 && ren2 && rad1==rad2); endmodule"""
    assert run(src, smoke(3)) == "pass"
    assert run(src.replace("rad1==rad2", "rad1!=rad2"), smoke(3)) == "fail"


def test_reference_and_rollover():
    src = """module source #(parameter DATA_WIDTH=4) (input clk,resetn,output [DATA_WIDTH-1:0] out);
    reg [DATA_WIDTH-1:0] ctr;
    always @(posedge clk) if(!resetn) ctr<=0; else ctr<=ctr+1;
    assign out=ctr^(ctr>>1); endmodule"""
    dec = """module decoder #(parameter WIDTH=8) (input [WIDTH-1:0] gray,output [WIDTH-1:0] bin);
    for(genvar i=0;i<WIDTH;i++) assign bin[i]=^gray[WIDTH-1:i]; endmodule"""
    for width in (4, 8):
        assert run(src, gray(width, "source")) == "pass"
        assert run(dec, gray(width, "decoder")) == "pass"
        assert run(src + "\n" + dec, gray(width, "chain")) == "pass"
        stuck = src.replace("ctr<=ctr+1", "if(!(&ctr)) ctr<=ctr+1")
        assert run(stuck, gray(width, "source")) == "fail"
        assert run(stuck + "\n" + dec, gray(width, "chain")) == "fail"


def test_recompute_tables():
    summary = json.loads((DATA / "summary.json").read_text())
    pool = rows(DATA / "candidates.csv")
    for strict, key in [(False, "primary"), (True, "strict")]:
        assert json.loads(json.dumps(summarize(pool, strict))) == summary[key]
    assert pairing(rows(DATA / "pairs.csv")) == summary["pair"]
