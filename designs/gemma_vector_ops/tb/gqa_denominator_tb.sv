// Softmax denominator of the unchanged attention lane, driven through the
// controller's MASS_MUL / MASS_ADD(0..2) sequence. It must be fma(S,ms,vs).
`timescale 1ns/1ps
module gqa_denominator_tb;
    `include "gqa_states.vh"
    `include "counts.vh"
    reg [175:0] rows[0:DENOMINATOR_ROWS-1];
    reg clk=0; always #5 clk=~clk;
    reg [4:0] state=IDLE; reg [3:0] step=0; reg first_key=0;
    reg [31:0] mass_bits, ms_bits, vs_bits;
    wire [32:0] mass_rec, ms_rec, vs_rec, mass_out;
    wire [31:0] result, delta_ieee, out_data;
    fNToRecFN #(8,24) c0(mass_bits,mass_rec), c1(ms_bits,ms_rec), c2(vs_bits,vs_rec);
    recFNToFN #(8,24) c3(mass_out,result);
    gqa_lane #(0) dut(.clk(clk),.resetn(1'b1),.state(state),.dim(8'd0),.head(2'd0),.step(step),
        .q_push(1'b0),.kv_push(1'b0),.first_key(first_key),.query_half(16'd0),.common_key(33'd0),
        .common_v(33'd0),.exp_result(33'd0),.inverse_in(33'd0),.exp_write(1'b0),.inverse_write(1'b0),
        .out_dim(8'd0),.delta_ieee(delta_ieee),.out_data(out_data),.mass(mass_out));
    integer i, tag, fused_bad[0:3], unfused_bad[0:3], count[0:3], failures;
    reg [31:0] fused, unfused;
    initial begin
        $readmemh("denominator.hex",rows);
        for (i=0;i<4;i=i+1) begin fused_bad[i]=0; unfused_bad[i]=0; count[i]=0; end
        for (i=0;i<DENOMINATOR_ROWS;i=i+1) begin
            {mass_bits,ms_bits,vs_bits,fused,unfused}=rows[i][159:0];
            tag=rows[i][167:164]; first_key=rows[i][160];
            @(negedge clk);
            dut.mass=mass_rec; dut.alpha=ms_rec; dut.beta=vs_rec;
            state=MASS_MUL;
            @(negedge clk); state=MASS_ADD; step=0;
            @(negedge clk); step=1;
            @(negedge clk); step=2;
            @(negedge clk); state=IDLE;
            count[tag]=count[tag]+1;
            if (result!==fused) fused_bad[tag]=fused_bad[tag]+1;
            if (result!==unfused) unfused_bad[tag]=unfused_bad[tag]+1;
        end
        failures=0;
        for (i=0;i<4;i=i+1) begin
            $display("rtl denominator tag=%0d rows=%0d mismatches fused=%0d unfused=%0d",
                     i,count[i],fused_bad[i],unfused_bad[i]);
            if (fused_bad[i]) failures=failures+1;
        end
        if (!unfused_bad[0] || !unfused_bad[3]) failures=failures+1;
        if (failures) $display("FAIL denominator"); else $display("PASS denominator is fused");
        $finish;
    end
endmodule
