// Gemma 3 270M binary32 vector engine. Opcodes and sample ordering in spec.md.
module gemma_vector_ops(
    input wire clk, input wire rst_n,
    input wire cmd_valid, output wire cmd_ready,
    input wire [2:0] cmd_op, input wire [9:0] cmd_len,
    input wire in_valid, output wire in_ready,
    input wire [31:0] in_x, in_a, in_b,
    output wire out_valid, input wire out_ready,
    output reg [31:0] out_data, output reg done, output reg error
);
    localparam RMS=0, ROPE=1, ADD=2, EMBED=3, QSCALE=4;
    typedef enum logic [4:0] {
        IDLE, LOAD, SUM_SQUARE, MEAN_REQ, MEAN_WAIT, ADD_EPS,
        ROOT_REQ, ROOT_WAIT, INV_REQ, INV_WAIT, FETCH, CALC,
        SECOND, EMIT
    } state_t;
    state_t state;
    reg [2:0] op;
    reg [9:0] length, index_q;
    reg [31:0] xmem[0:639], amem[0:639];
    reg [31:0] sinmem[0:127], uppermem[0:127];
    reg [31:0] x, a, sin_coeff, upper;
    wire [9:0] address = op==ROPE ? {3'b000,index_q[6:0]} : index_q;
    wire cmd_good = (cmd_op==RMS && (cmd_len==256 || cmd_len==640)) ||
                    ((cmd_op==ROPE || cmd_op==QSCALE) && cmd_len==256) ||
                    ((cmd_op==ADD || cmd_op==EMBED) && cmd_len==640);

    assign cmd_ready = state==IDLE;
    assign in_ready = state==LOAD;
    assign out_valid = state==EMIT;

    always @(posedge clk) begin
        if (rst_n && in_ready && in_valid) begin
            xmem[index_q] <= in_x;
            amem[index_q] <= in_a;
            if (op==ROPE && !index_q[7]) sinmem[index_q[6:0]] <= in_b;
            if (op==ROPE && index_q[7]) uppermem[index_q[6:0]] <= in_x;
        end
        if (state==FETCH) begin
            x <= xmem[address];
            a <= amem[address];
            upper <= uppermem[index_q[6:0]];
            sin_coeff <= sinmem[index_q[6:0]];
        end
    end

    reg [31:0] gain, temporary, first_term, mean, eps_mean, root;
    reg [31:0] mul_a, mul_b, add_a, add_b;
    reg subtract;
    always @* begin
        mul_a=x; mul_b=gain;
        case (state)
            LOAD: begin mul_a=in_x; mul_b=in_x; end
            CALC: case (op)
                // Rounded partner product: x1*sin for the lower half, x1*cos for the upper.
                ROPE: begin mul_a=upper; mul_b=index_q[7] ? a : sin_coeff; end
                EMBED: mul_b=32'h41ca62c2;
                QSCALE: mul_b=32'h3d800000;
                default: mul_b=gain;
            endcase
            SECOND: begin mul_a=temporary; mul_b=a; end
            default: ;
        endcase
        add_a=x; add_b=a; subtract=0;
        case (state)
            ADD_EPS: begin add_a=mean; add_b=32'h358637bd; end
            default: ;
        endcase
    end

    wire [32:0] mul_a_rec,mul_b_rec,product,add_a_rec,add_b_rec,addition;
    wire [31:0] product_f32,addition_f32;
    fNToRecFN #(8,24) cm0(mul_a,mul_a_rec), cm1(mul_b,mul_b_rec);
    mulRecFN #(8,24) multiply(1'b1,mul_a_rec,mul_b_rec,3'b000,product,);
    recFNToFN #(8,24) cp(product,product_f32);
    fNToRecFN #(8,24) ca0(add_a,add_a_rec), ca1(add_b,add_b_rec);
    addRecFN #(8,24) add(1'b1,subtract,add_a_rec,add_b_rec,3'b000,addition,);
    recFNToFN #(8,24) ca2(addition,addition_f32);

    // The board library contracts the x0 product of each RoPE output (VEC-04):
    // out[i]=fma(x0,cos,-(x1*sin)), out[i+128]=fma(x0,sin,x1*cos).
    wire [32:0] fuse_a_rec,fuse_b_rec,fuse_c_rec,fused;
    wire [31:0] fused_f32;
    fNToRecFN #(8,24) cf0(x,fuse_a_rec), cf1(index_q[7] ? sin_coeff : a,fuse_b_rec),
                      cf2(first_term,fuse_c_rec);
    mulAddRecFN #(8,24) rotate(1'b1,{1'b0,!index_q[7]},fuse_a_rec,fuse_b_rec,fuse_c_rec,
                               3'b000,fused,);
    recFNToFN #(8,24) cf3(fused,fused_f32);

    reg [32:0] square;
    wire [64:0] square64,sum_next,denominator,quotient;
    reg [64:0] sum;
    recFNToRecFN #(8,24,11,53) widen(1'b1,square,3'b000,square64,);
    addRecFN #(11,53) accumulator(1'b1,1'b0,sum,square64,3'b000,sum_next,);
    wire [63:0] den_bits = length==640 ? 64'h4084000000000000 : 64'h4070000000000000;
    fNToRecFN #(11,53) cden(den_bits,denominator);
    wire mean_ready, mean_valid;
    divSqrtRecFN_small #(11,53,0) divide_sum(
        rst_n,clk,1'b1,mean_ready,state==MEAN_REQ,1'b0,sum,denominator,3'b000,
        mean_valid,,quotient,);
    wire [32:0] mean32;
    wire [31:0] mean_bits;
    recFNToRecFN #(11,53,8,24) narrow(1'b1,quotient,3'b000,mean32,);
    recFNToFN #(8,24) cmean(mean32,mean_bits);

    wire root_ready, root_valid;
    wire [32:0] ds_a,ds_b,ds_out;
    wire [31:0] ds_bits;
    fNToRecFN #(8,24) croot_a(state==ROOT_REQ ? eps_mean : 32'h3f800000,ds_a);
    fNToRecFN #(8,24) croot_b(root,ds_b);
    divSqrtRecFN_small #(8,24,0) divide_root(rst_n,clk,1'b1,root_ready,
        state==ROOT_REQ || state==INV_REQ,state==ROOT_REQ,ds_a,ds_b,3'b000,
        root_valid,,ds_out,);
    recFNToFN #(8,24) croot(ds_out,ds_bits);

    always @(posedge clk) begin
        if (!rst_n) begin
            state<=IDLE; done<=0; error<=0; index_q<=0; out_data<=0;
        end else begin
            done<=0; error<=0;
            case (state)
                IDLE: if (cmd_valid) begin
                    if (cmd_good) begin
                        op<=cmd_op; length<=cmd_len; index_q<=0; sum<=0; state<=LOAD;
                    end else begin
                        error<=1; done<=1;
                    end
                end
                LOAD: if (in_valid) begin
                    if (op==RMS) begin square<=product; state<=SUM_SQUARE; end
                    else if (index_q==length-1'b1) begin index_q<=0; state<=FETCH; end
                    else index_q<=index_q+1'b1;
                end
                SUM_SQUARE: begin
                    sum<=sum_next;
                    if (index_q==length-1'b1) begin index_q<=0; state<=MEAN_REQ; end
                    else begin index_q<=index_q+1'b1; state<=LOAD; end
                end
                MEAN_REQ: if (mean_ready) state<=MEAN_WAIT;
                MEAN_WAIT: if (mean_valid) begin mean<=mean_bits; state<=ADD_EPS; end
                ADD_EPS: begin eps_mean<=addition_f32; state<=ROOT_REQ; end
                ROOT_REQ: if (root_ready) state<=ROOT_WAIT;
                ROOT_WAIT: if (root_valid) begin root<=ds_bits; state<=INV_REQ; end
                INV_REQ: if (root_ready) state<=INV_WAIT;
                INV_WAIT: if (root_valid) begin gain<=ds_bits; state<=FETCH; end
                FETCH: state<=CALC;
                CALC: case (op)
                    RMS: begin temporary<=product_f32; state<=SECOND; end
                    ROPE: begin first_term<=product_f32; state<=SECOND; end
                    ADD: begin out_data<=addition_f32; state<=EMIT; end
                    default: begin out_data<=product_f32; state<=EMIT; end
                endcase
                SECOND: begin out_data<=op==ROPE ? fused_f32 : product_f32; state<=EMIT; end
                EMIT: if (out_ready) begin
                    if (index_q==length-1'b1) begin done<=1; state<=IDLE; end
                    else begin index_q<=index_q+1'b1; state<=FETCH; end
                end
                default: state<=IDLE;
            endcase
        end
    end
`ifdef FORMAL
    reg formal_started = 0;
    always @(posedge clk) begin
        if (!formal_started) assume(!rst_n);
        formal_started<=1;
    end
    always @(posedge clk) if (formal_started && rst_n && $past(rst_n)) begin
        if ($past(out_valid && !out_ready)) begin
            assert(out_valid); assert(out_data==$past(out_data));
        end
        if (state!=IDLE) assert(index_q<length);
        if ($past(state==LOAD && !in_valid)) assert(state==LOAD && index_q==$past(index_q));
        if (done && !error) assert($past(out_valid && out_ready && index_q==length-1'b1));
    end
`endif
endmodule
