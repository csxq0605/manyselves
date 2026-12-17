module PathUnit(
    input wire clk,
    input wire reset,
    input wire serial_in,
    input wire shift_en,
    input wire load,
    input wire run,
    output wire [3:0] count,
    output wire last_cycle
);
    reg [3:0] duration;
    reg [3:0] remaining;
    reg [9:0] divider;

    // Include the fourth bit when load coincides with the final shift.
    wire [3:0] next_duration = shift_en ? {duration[2:0], serial_in} : duration;
    assign count = remaining;
    assign last_cycle = run && (remaining == 4'd0) && (divider == 10'd999);

    always @(posedge clk) begin
        if (reset) begin
            duration  <= 4'd0;
            remaining <= 4'd0;
            divider   <= 10'd0;
        end else begin
            duration <= next_duration;
            if (load) begin
                remaining <= next_duration;
                divider   <= 10'd0;
            end else if (run) begin
                if (divider == 10'd999) begin
                    divider <= 10'd0;
                    if (remaining != 4'd0)
                        remaining <= remaining - 4'd1;
                end else begin
                    divider <= divider + 10'd1;
                end
            end
        end
    end
endmodule
module TopModule(
    input wire clk,
    input wire reset,
    input wire data,
    output wire [3:0] count,
    output wire counting,
    output wire done,
    input wire ack
);
    localparam [3:0] SEARCH = 0, GOT1 = 1, GOT11 = 2, GOT110 = 3,
                     BIT3 = 4, BIT2 = 5, BIT1 = 6, BIT0 = 7,
                     RUN = 8, WAIT_ACK = 9;
    reg [3:0] state;
    wire last_cycle;
    wire shift_en = (state == BIT3) || (state == BIT2) || (state == BIT1);

    assign counting = (state == RUN);
    assign done = (state == WAIT_ACK);

    PathUnit path(
        .clk(clk),
        .reset(reset),
        .serial_in(data),
        .shift_en(shift_en),
        .load(state == BIT0),
        .run(counting),
        .count(count),
        .last_cycle(last_cycle)
    );

    always @(posedge clk) begin
        if (reset)
            state <= SEARCH;
        else begin
            case (state)
                SEARCH:   state <= data ? GOT1 : SEARCH;
                GOT1:     state <= data ? GOT11 : SEARCH;
                GOT11:    state <= data ? GOT11 : GOT110;
                GOT110:   state <= data ? BIT3 : SEARCH;
                BIT3:     state <= BIT2;
                BIT2:     state <= BIT1;
                BIT1:     state <= BIT0;
                BIT0:     state <= RUN;
                RUN:      if (last_cycle) state <= WAIT_ACK;
                WAIT_ACK: if (ack) state <= SEARCH;
                default:  state <= SEARCH;
            endcase
        end
    end
endmodule
