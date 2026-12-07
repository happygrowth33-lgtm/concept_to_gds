// One pipelined finite recoded-binary64 adder/subtractor. Three low bits
// retain guard, round and sticky. Nonzero intermediates cannot underflow f64.
// Launch at edge n, result stable after n+6; no combinational normalization
// path crosses the aligned subtraction, leading-zero count and rounding stages.
module exp_folded_add(input clk,ce,sub,input [64:0] a,b,output reg [64:0] result);
    reg [64:0] a0,b0;
    always @(posedge clk) if(ce) begin a0<=a; b0<={b[64]^sub,b[63:0]}; end
    wire swap=b0[63:0]>a0[63:0];
    wire [64:0] big=swap?b0:a0, small_arg=swap?a0:b0;
    wire [11:0] diff=big[63:52]-small_arg[63:52];
    reg [5:0] distance1;
    reg [52:0] big1,small1;
    reg [11:0] exp1,exp2,exp3,exp4,exp5;
    reg do_sub1,do_sub2,sgn1,sgn2,sgn3,sgn4,sgn5;
    always @(posedge clk) if(ce) begin
        big1<=big[63:61]==0 ? 0 : {1'b1,big[51:0]};
        small1<=small_arg[63:61]==0 ? 0 : {1'b1,small_arg[51:0]};
        distance1<=diff>=56 ? 6'd56 : diff[5:0];
        exp1<=big[63:52]; do_sub1<=big[64]^small_arg[64]; sgn1<=big[64];
    end
    wire [55:0] pre_shift={small1,3'b000};
    wire jam=|(pre_shift & ~(56'hff_ffff_ffff_ffff<<distance1));
    reg [55:0] large2,aligned2;
    always @(posedge clk) if(ce) begin
        large2<={big1,3'b000};
        aligned2<=(pre_shift>>distance1)|jam;
        exp2<=exp1; do_sub2<=do_sub1; sgn2<=sgn1;
    end
    reg [56:0] mag3;
    always @(posedge clk) if(ce) begin
        mag3<=do_sub2 ? ({1'b0,large2}-{1'b0,aligned2}) :
                        ({1'b0,large2}+{1'b0,aligned2});
        exp3<=exp2; sgn3<=sgn2;
    end
    wire [5:0] left_count;
    countLeadingZeros #(56,6) lzc(mag3[55:0],left_count);
    reg [55:0] mag4,norm5;
    reg [5:0] left4;
    reg zero4,zero5;
    always @(posedge clk) if(ce) begin
        mag4<=mag3[56] ? (mag3[56:1]|mag3[0]) : mag3[55:0];
        left4<=mag3[56] ? 0 : left_count;
        exp4<=exp3+mag3[56]; sgn4<=sgn3; zero4<=mag3==0;
        norm5<=mag4<<left4;
        exp5<=exp4-left4; sgn5<=sgn4; zero5<=zero4;
    end
    wire [53:0] rounded={1'b0,norm5[55:3]}+(norm5[2] && (|norm5[1:0] || norm5[3]));
    wire [11:0] eout=exp5+rounded[53];
    always @(posedge clk) if(ce)
        result<=zero5 ? 65'b0 : {sgn5,eout,rounded[51:0]};
endmodule
