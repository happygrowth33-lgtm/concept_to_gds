module properties (input clk, reset, enable);
    wire [7:0] count;
    pulse_counter dut (.clk(clk), .reset(reset), .enable(enable), .count(count));

    reg past_valid = 0;
    always @(posedge clk) begin
        past_valid <= 1;
        if (past_valid) begin
            if ($past(reset))
                assert(count == 8'd0);
            else if ($past(enable))
                assert(count == $past(count) + 8'd1);
            else
                assert(count == $past(count));
        end
    end
endmodule
