// Single-precision recoded values inside arithmetic, standard IEEE words at memories.
module gqa_widen(input [15:0] h,output [32:0] f);
    wire [16:0] rh;
    fNToRecFN #(5,11) pack(h,rh);
    recFNToRecFN #(5,11,8,24) wide(1'b1,rh,3'b0,f,);
endmodule
module gqa_narrow(input [32:0] f,output [15:0] h);
    wire [16:0] rh;
    recFNToRecFN #(8,24,5,11) small_r(1'b1,f,3'b0,rh,);
    recFNToFN #(5,11) unpack(rh,h);
endmodule

// Three register cuts split the fused-product alignment, integer multiply/add,
// and cancellation/normalization. Only the specified FP32 result is rounded.
module gqa_fma_pipe(input clk,input [32:0] a,b,c,output [32:0] out);
    wire [23:0] ap,bp;
    wire [47:0] cp;
    wire [46:0] side;
    mulAddRecFNToRaw_preMul #(8,24) align(1'b1,2'b0,a,b,c,3'b0,ap,bp,cp,
        side[46:41],side[40:31],side[30:26],side[25:0]);
    reg [46:0] side1,side2;
    reg [23:0] a1,b1;
    reg [47:0] c1;
    reg [48:0] product2;
    reg [41:0] raw3;
    wire [41:0] raw;
    always @(posedge clk) begin
        side1<=side; a1<=ap; b1<=bp; c1<=cp;
        side2<=side1; product2<=a1*b1+c1;
        raw3<=raw;
    end
    mulAddRecFNToRaw_postMul #(8,24) normalize(side2[46:41],side2[40:31],side2[30:26],
        side2[25:0],product2,3'b0,raw[41],raw[40],raw[39],raw[38],raw[37],
        raw[36:27],raw[26:0]);
    roundRawFNToRecFN #(8,24,0) finish(1'b1,raw3[41],1'b0,raw3[40],raw3[39],
        raw3[38],raw3[37],raw3[36:27],raw3[26:0],3'b0,out,);
endmodule
