`timescale 1ns/1ps
module review_tb;
    reg clk, reset, in_valid, out_ready;
    wire in_ready, out_valid;
    // A packed record contains the complete input payload for either DUT.
    reg [154:0] payload;
    wire [128:0] observed;
`ifdef STORAGE
    wire [63:0] in_query = payload[63:0];
    wire [63:0] in_vector = payload[127:64];
    wire [15:0] in_id = payload[143:128];
    wire [10:0] in_threshold = payload[154:144];
    wire [15:0] out_id;
    wire [10:0] out_distance;
    assign observed = {102'd0, out_id, out_distance};
    storage_filter dut(.*);
`else
    wire [31:0] in_a = payload[31:0];
    wire [31:0] in_b = payload[63:32];
    wire in_last = payload[64];
    wire [127:0] out_data;
    wire out_last;
    assign observed = {out_last, out_data};
    gemm_tile dut(.*);
`endif

    reg [3:0] schedule [0:511]; // reset mode, sink ready, source offer
    reg [154:0] records [0:1023]; // 8 slots x 2 reset epochs x 64 records
    string schedule_file, record_file;
    integer slot, cycle, index_in_epoch, epoch, mode;
    reg [3:0] controls;
    reg recent_input, holding, stalled_work, partial_tile, targeted_reset_done;

    initial begin
        if (!$value$plusargs("schedule=%s",schedule_file) ||
            !$value$plusargs("records=%s",record_file)) $fatal;
        $readmemh(schedule_file,schedule);
        $readmemh(record_file,records);
        clk = 0;
        for (slot=0; slot<8; slot=slot+1) begin
            index_in_epoch=0; epoch=0; recent_input=0; holding=0; stalled_work=0;
            partial_tile=0; targeted_reset_done=0;
            for (cycle=0; cycle<80; cycle=cycle+1) begin
                controls = (cycle<64) ? schedule[slot*64+cycle] : 4'b0010;
                mode = controls[3:2];
                reset = (cycle==0) || (mode==1 && cycle==31) ||
                    (mode==2 && !targeted_reset_done && cycle>=16 &&
                    (stalled_work || partial_tile || (cycle>=34 && recent_input) || cycle==47));
                out_ready = controls[1];
                in_valid = holding || controls[0];
                payload = records[slot*128 + epoch*64 + index_in_epoch];
                #4;
                $display("T %0d %0d %b %b %b %b %b %h %h", slot, cycle,
                         reset, in_valid, in_ready, out_valid, out_ready, payload, observed);
                if (reset) begin
                    holding=0; stalled_work=0; partial_tile=0; recent_input=0;
                    if (cycle!=0) begin
                        targeted_reset_done=1; epoch=1; index_in_epoch=0;
                    end
                end else begin
                    recent_input = in_valid && (in_ready === 1'b1);
                    holding = in_valid && (in_ready !== 1'b1);
                    stalled_work = (out_valid === 1'b1) && !out_ready;
                    if (in_valid && in_ready) begin
                        index_in_epoch=index_in_epoch+1;
`ifndef STORAGE
                        partial_tile=!in_last;
`endif
                    end
                end
                #1 clk=1; #5 clk=0;
            end
        end
        $finish;
    end
endmodule
