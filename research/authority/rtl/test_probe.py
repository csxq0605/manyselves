import shutil

import pytest

from research.authority.rtl.probe import (
    Port,
    check,
    compare_ports,
    extract,
    harness,
    interface,
    restricted,
    stimuli,
)

SIM = pytest.mark.skipif(
    not (shutil.which("iverilog") and shutil.which("vvp") and shutil.which("prlimit")),
    reason="requires Icarus Verilog 12 and prlimit",
)
COMB = " - input  a\n - input b,\n - output z"
SEQ = " - input clk\n - input aresetn\n - input d ( 8  bits)\n - output q (8 bits)"


def test_contracts_and_stimuli():
    ports, changes = interface(COMB)
    assert not changes
    assert [tuple(s.values()) for s in stimuli(ports)] == [(0, 0), (0, 1), (1, 0), (1, 1)]
    ports, _ = interface(SEQ)
    samples = list(stimuli(ports))
    assert len(samples) == 226
    assert [s["aresetn"] for s in samples[:4]] == [0, 0, 0, 1]
    assert samples[10]["d"] == 255 and "clk" not in samples[10]
    assert harness(ports).count("$display") == 2 * len(samples)
    assert len(list(stimuli(interface("- output q")[0]))) == 1
    many = interface(" - input a (255 bits)\n - output q")[0]
    assert len(list(stimuli(many))) == 196
    assert max(s["a"] for s in stimuli(many)) == 2**255 - 1
    ports, changes = interface("- input clk\n- input q\nsingle D flip-flop")
    assert ports[-1] == Port("output", "q", 1) and changes == ("dff-output-direction",)
    ports, changes = interface("8-bit 2-to-1 mux\nmodule TopModule(input [7:0] a, output reg out);")
    assert ports[-1] == Port("output", "out", 8) and changes == ("mux-output-width",)
    with pytest.raises(ValueError):
        interface("- input x\n- output x")


def test_extraction_does_not_fix_or_run_incomplete_hdl():
    assert extract("Here is:\n```sv\nmodule a; // endmodule\n") == ""
    assert extract("`module x; endmodule`") == "module x; endmodule\n"
    assert not restricted(extract('module x; initial $display("hi"); endmodule'))
    assert not restricted(extract("module x;\n`include FILE\nendmodule"))
    assert not restricted("module x; initial $finish; endmodule")
    assert restricted(extract("module x; /* hello */ localparam Y=$clog2(8); endmodule"))
    assert check(COMB, "module x;").state == "incomplete"
    assert check(COMB, "module x; initial $stop; endmodule").state == "restricted"


def test_unrecognized_simulator_does_not_silently_approve():
    with pytest.raises(RuntimeError):
        compare_ports("", interface(COMB)[0])


@SIM
def test_signature_is_of_behavior():
    a = check(COMB, "module TopModule(input a,b,output z);assign z=a^b;endmodule")
    b = check(COMB, "module TopModule(input b,a,output z);assign z=a!=b;endmodule")
    c = check(COMB, "module TopModule(input a,b,output z);assign z=a|b;endmodule")
    assert a.trace == ("0", "1", "1", "0")
    assert a.key and a.key == b.key and b.detail == "reordered"
    assert c.key and a.key != c.key
    assert check(COMB, "module TopModule(input a,b,output [1:0] z);endmodule").state == "ports"
    assert check(COMB, "module TopModule(input a);endmodule").state == "compile"


@SIM
def test_timing_and_unknown_outputs():
    dut = """module TopModule(input clk, aresetn, input [7:0] d, output reg [7:0] q);
    always @(posedge clk) if (!aresetn) q <= 0; else q <= d;
    endmodule"""
    checked = check(SEQ, dut)
    stimuli_seq = list(stimuli(interface(SEQ)[0]))
    assert [int(v, 2) for v in checked.trace[1::2]] == [
        s["d"] if s["aresetn"] else 0 for s in stimuli_seq
    ]
    undriven = check("- output q", "module TopModule(output q);endmodule")
    assert undriven.trace == ("z",)
