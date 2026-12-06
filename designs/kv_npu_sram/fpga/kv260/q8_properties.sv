module q8_properties(input clk, reset, input [10:0] control, input [31:0] write_data);
    wire [31:0] read_data;
    wire [1:0] status;
    kv_npu_kv260 dut (.*);
    wire bus_reset = reset || control[10];
    wire pending = control[9] != status[0];
    reg past_valid = 0;
    reg [1:0] age = 0;

    always @(posedge clk) begin
        past_valid <= 1;
        if (!past_valid) assume(bus_reset);
        // One outstanding request. Hold command and payload until acknowledgement.
        if (past_valid && $past(pending && !bus_reset) && !bus_reset)
            assume($stable({control, write_data}));
        if (pending && !bus_reset)
            assume((control[7:0] >= 8'h24 && control[7:0] <= 8'h3c &&
                    control[1:0] == 0) || control[7:0] == 8'h44);

        if (bus_reset || !pending) age <= 0;
        else age <= age + 1'b1;
        if (past_valid && !bus_reset) assert(age != 3 || !pending);

        if (past_valid) begin
            if ($past(bus_reset))
                assert({status, read_data} == {1'b0, $past(control[9]), 32'b0});
            else if ($stable(status[0]))
                assert($stable({status[1], read_data}));
            else begin
                assert($past(pending));
                if ($past(control[8]) || status[1]) assert(read_data == 0);
                if ($past(control[8:0]) == 9'h024)
                    assert(!status[1] && read_data == 32'h51384431);
            end
        end
    end
endmodule
