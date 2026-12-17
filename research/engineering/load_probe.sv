// A public-specification probe. Check the first count only, not the whole timer.
// Exercise the actual data path separately under both legal command encodings.
module load_probe;
    reg clk = 0, data, reset, shift_en, load;
    wire [3:0] count, local_count;
    wire counting, done, last_cycle;
    integer delay, bit_index, encoding, missed, local_missed;
    TopModule dut(clk, reset, data, count, counting, done, 1'b0);
    PathUnit isolated(clk, reset, data, shift_en, load, 1'b0, local_count, last_cycle);

    task tick(input value);
        begin
            data = value;
            #1 clk = 1;
            #1 clk = 0;
        end
    endtask

    initial begin
        for (encoding = 0; encoding < 2; encoding = encoding + 1) begin
            missed = 0;
            local_missed = 0;
            for (delay = 0; delay < 16; delay = delay + 1) begin
                shift_en = 0;
                load = 0;
                reset = 1;
                tick(0);
                reset = 0;
                tick(1); tick(1); tick(0); tick(1);
                for (bit_index = 3; bit_index >= 0; bit_index = bit_index - 1) begin
                    load = (bit_index == 0);
                    shift_en = !load || encoding;
                    tick(delay[bit_index]);
                end
                if (counting !== 1'b1 || count !== delay[3:0])
                    missed = missed + 1;
                if (local_count !== delay[3:0])
                    local_missed = local_missed + 1;
            end
            $display("%0d %0d %0d", encoding, local_missed, missed);
        end
    end
endmodule
