module guard_local(input clk,resetn,start,s_valid,input [31:0] rows,row_base,input [127:0] s_data);
    wire [1:0] state;
    wire [31:0] rows_left;
    wire [4:0] block_index;
    wire [16:0] beat_phase;
    wire [7:0] complete;
    wire s_ready;
    projections dut(.clk(clk),.resetn(resetn),.start(start),.s_valid(s_valid),.rows(rows),.row_base(row_base),
        .s_data(s_data),.s_ready(s_ready),.state(state),.rows_left(rows_left),.block_index(block_index),
        .beat_phase(beat_phase),.complete(complete));
    wire finish_phase=|(beat_phase & 17'b10101010101010100);
    wire final_block=state==2 && rows_left==1 && block_index==19;
    reg past=0;
    always @(posedge clk) begin
        past<=1;
        if (!past) assume(!resetn);
        if(past && $past(resetn)) begin
            if(state==0 || state==3 || (final_block && |complete)) assert(!s_ready);
            if($past(final_block && !(|complete) && s_valid && s_ready && finish_phase))
                assert(final_block && |complete && !s_ready);
            if($past(final_block && |complete)) assert(state==3 && !s_ready);
        end
    end
endmodule
