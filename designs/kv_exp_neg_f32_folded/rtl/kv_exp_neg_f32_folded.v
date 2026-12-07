module kv_exp_neg_f32_folded(
    input wire clk, reset, in_valid, output wire in_ready,
    input wire [31:0] in_data,
    output wire out_valid, input wire out_ready, output wire [31:0] out_data
);
    reg [47:0] present,force_zero;
    reg [2:0] phase,used;
    reg [1:0] wr,rd;
    reg [31:0] fifo[0:3];
    wire [31:0] arg=fifo[rd];
    wire ce=!present[47] || out_ready;
    wire issue=ce && phase==0 && used!=0;
    assign in_ready=!reset && (used!=4 || issue);
    assign out_valid=!reset && present[47];
    wire push=in_valid && in_ready;
    wire tiny=arg[31] && arg[30:0]>31'h42cff1b4;
    always @(posedge clk) begin
        if(reset) begin used<=0;rd<=0;wr<=0;present<=0;phase<=0;end
        else begin
            if(push) begin fifo[wr]<=in_data; wr<=wr+1'b1; end
            if(issue) rd<=rd+1'b1;
            case({push,issue})
                2'b10:used<=used+1'b1;
                2'b01:used<=used-1'b1;
                default:used<=used;
            endcase
            if(ce) begin
                present<={present[46:0],issue};
                force_zero<={force_zero[46:0],tiny};
                if(phase!=0 || issue || |present) phase<=phase==5 ? 0 : phase+1'b1;
            end
        end
    end
    wire [32:0] x32;
    wire [64:0] x64,invln,c0,c1,c2,one;
    fNToRecFN #(8,24) decode(tiny ? 32'b0 : arg,x32);
    recFNToRecFN #(8,24,11,53) widen(1'b1,x32,3'b000,x64,);
    fNToRecFN #(11,53) cinv(64'h40471547652b82fe,invln);
    fNToRecFN #(11,53) cc0(64'h3ebc6af84b912394,c0);
    fNToRecFN #(11,53) cc1(64'h3f2ebfce50fac4f3,c1);
    fNToRecFN #(11,53) cc2(64'h3f962e42ff0c52d6,c2);
    fNToRecFN #(11,53) cone(64'h3ff0000000000000,one);
    wire [64:0] m,a;
    reg [64:0] md[1:2],ad[1:5];
    integer j;
    always @(posedge clk) if(ce) begin
        md[1]<=m; md[2]<=md[1];
        ad[1]<=a;
        for(j=2;j<=5;j=j+1) ad[j]<=ad[j-1];
    end

    wire [13:0] ki_wire;
    reg [13:0] ki;
    wire [64:0] kd_wire,scale_wire;
    reg [64:0] kd;
    `include "expf_table.vh"
    recFNToIN #(11,53,14) nearest_away(1'b1,m,3'b100,1'b1,ki_wire,);
    iNToRecFN #(14,11,53) cast_k(1'b1,1'b1,ki,3'b000,kd_wire,);
    wire [63:0] sbits=table_entry(ki[4:0])+{{3{ki[13]}},ki,47'b0};
    fNToRecFN #(11,53) decode_scale(sbits,scale_wire);
    // Scale is used 34 clocks after it is computed. Save only one entry per
    // context, overwriting it after the last read (a six-deep FIFO of scales).
    reg [64:0] scale_history[0:5];
    integer k;
    always @(posedge clk) if(ce) begin
        ki<=ki_wire;
        kd<=kd_wire;
        if(phase==1) begin
            scale_history[0]<=scale_wire;
            for(k=1;k<=5;k=k+1) scale_history[k]<=scale_history[k-1];
        end
    end

    // Static schedule, offsets relative to issue. The multiplier first feeds
    // range reduction (0), then c0*r (15), c2*r (19), r*r (20),
    // poly0*r*r (28) and final scale (41). Each uses a different phase.
    reg [64:0] ma,mb,aa,ab;
    always @* begin
        case(phase)
            0:begin ma=x64;  mb=invln; end
            1:begin ma=c2;   mb=ad[4]; end
            2:begin ma=ad[5];mb=ad[5]; end
            3:begin ma=c0;   mb=a; end
            4:begin ma=a;    mb=md[2]; end
            default:begin ma=a; mb=scale_history[5]; end
        endcase
        // Subtract k (8), add c1 (21), add one (25), combine terms (34).
        case(phase)
            2:begin aa=md[2];ab=kd; end
            3:begin aa=m;ab=c1; end
            1:begin aa=m;ab=one; end
            default:begin aa=m;ab=ad[2]; end
        endcase
    end
    exp_folded_mul multiply(clk,ce,ma,mb,m);
    exp_folded_add add(clk,ce,phase==2,aa,ab,a);
    wire [32:0] result32;
    wire [31:0] ieee;
    recFNToRecFN #(11,53,8,24) narrow(1'b1,m,3'b000,result32,);
    recFNToFN #(8,24) encode(result32,ieee);
    reg [31:0] out_bits;
    always @(posedge clk) if(ce) out_bits<=ieee;
    assign out_data=force_zero[47] ? 32'b0 : out_bits;
endmodule
