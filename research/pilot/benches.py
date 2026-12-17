"""Public requirements only. No official testbench or candidate labels as inputs."""

CLOCK = """
reg clk=0, resetn=0;
task tick; begin #2 clk=1; #2 clk=0; end endtask
"""
PROBES = {
    2: (
        "wire [3:0] out;",
        """
    tick; if(out!==0) $finish;
    resetn=1; tick; if(out!==1) $finish;
    tick; if(out!==3) $finish;""",
    ),
    3: (
        """reg [15:0] din=37; reg [4:0] wad1=2,rad1=2,rad2=2;
    reg wen1=0,ren1=0,ren2=0; wire [15:0] dout1,dout2; wire collision;""",
        """tick; resetn=1; wen1=1; tick;
    wen1=0; ren1=1; ren2=1; tick;
    if(dout1!==37 || dout2!==37 || collision!==1) $finish;""",
    ),
    4: ("reg [7:0] din=1,tap=1; wire [7:0] dout;", "tick; resetn=1; tick; if(dout!==128) $finish;"),
    5: (
        "reg [7:0] din=0; reg sortit=0; wire [64:0] dout; integer i;",
        """
    tick; resetn=1;
    for(i=1;i<=8;i=i+1) begin din=i; tick; end
    sortit=1; tick; if(dout[63:0]!==64'h0102030405060708) $finish;""",
    ),
    6: (
        "reg [7:0] din=0; wire [17:0] dout; wire run; integer i;",
        """
    tick; resetn=1;
    for(i=1;i<=6;i=i+1) begin din=i; tick; end
    if(dout!==32 || run!==1) $finish;""",
    ),
    7: (
        """reg [7:0] din=73; reg [2:0] addr=3; reg wr=0,rd=0;
    wire [7:0] dout; wire error;""",
        """
    tick; resetn=1; wr=1; tick; wr=0; rd=1; tick;
    if(dout!==73 || error!==0) $finish;""",
    ),
    8: (
        "reg [4:0] init=5'b10101; reg din=0; wire seen; integer i;",
        """
    tick; resetn=1;
    for(i=4;i>=0;i=i-1) begin din=init[i]; tick; end
    if(seen!==1) $finish;""",
    ),
    9: (
        "reg [7:0] gray; wire [7:0] bin;",
        """
    gray=0; #2; if(bin!==0) $finish;
    gray=1; #2; if(bin!==1) $finish;
    gray=3; #2; if(bin!==2) $finish;""",
    ),
    10: (
        "reg din=0; wire dout;",
        """
    tick; resetn=1; din=1; tick; din=0; tick; din=1; tick;
    if(dout!==1) $finish;""",
    ),
}


def smoke(task):
    declarations, body = PROBES[task]
    return f"""module probe;
    {CLOCK}
    {declarations}
    model dut(.*);
    initial begin
    {body}
    $display("CHECK_OK"); $finish;
    end
    endmodule"""


def gray(width, mode):
    """Check a complete cycle with known-good inputs, or with both actual modules."""
    source = "source #(.DATA_WIDTH(W)) a(.clk(clk),.resetn(resetn),.out(gray));"
    decoder = "decoder #(.WIDTH(W)) b(.gray(gray),.bin(bin));"
    if mode == "source":
        decoder = ""
        test = "gray !== (index ^ (index >> 1))"
    elif mode == "decoder":
        source = "assign gray = index ^ (index >> 1);"
        test = "bin !== index"
    else:
        test = "bin !== index"
    return f"""module probe;
    {CLOCK}
    localparam W={width};
    reg [W-1:0] index;
    wire [W-1:0] gray,bin;
    integer i;
    {source}
    {decoder}
    initial begin
    for(i=0;i<=(1<<W);i=i+1) begin
        index=i; tick; if({test}) $finish; resetn=1;
    end
    $display("CHECK_OK"); $finish;
    end
    endmodule"""
