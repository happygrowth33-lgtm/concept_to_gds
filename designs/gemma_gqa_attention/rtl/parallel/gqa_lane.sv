module gqa_lane #(
    parameter HEAD = 0,
    parameter SLOTS = 1,
    parameter COUNTER_MEM = 1
)(
    input clk, resetn,
    input [4:0] state,
    input [7:0] dim,
    input [1:0] head,
    input [3:0] step,
    input [1:0] red_phase,
    input [1:0] red_group,
    input slot,
    input exp_slot,
    input out_read_slot,
    input q_push, dot_push, first_key,
    input [15:0] query_half,
    input [32:0] common_key, common_v, exp_result, inverse_in,
    input exp_write, inverse_write,
    input [7:0] out_dim,
    output [31:0] delta_ieee, out_data,
    output [32:0] mass_out
);
    `include "gqa_states.vh"

    wire [32:0] one;
    generate
        if (COUNTER_MEM) begin : gen_const_one
            assign one = 33'h080000000;
        end else begin : gen_hf_one
            fNToRecFN #(8,24) const1(32'h3f800000, one);
        end
    endgenerate

    reg [15:0] q_r, acc_r;
    reg [4:0] pv_valid;
    reg [4:0] pv_slot;
    reg [7:0] pv_addr[0:4];
    wire [15:0] result_half;

    generate
        if (SLOTS == 1) begin : gen_mem_1slot
            (* ram_style="block" *) reg [15:0] qram[0:255];
            (* ram_style="block" *) reg [15:0] accram[0:255];
            always @(posedge clk) begin
                q_r <= qram[dim];
                if (q_push && head == HEAD) qram[dim] <= query_half;
                acc_r <= accram[(state == OUT_READ || state == OUT_SEND) ? out_dim : dim];
                if (pv_valid[4]) accram[pv_addr[4]] <= result_half;
            end
        end else begin : gen_mem_2slot
            (* ram_style="block" *) reg [15:0] qram[0:511];
            (* ram_style="block" *) reg [15:0] accram[0:511];
            wire [8:0] acc_raddr = (state == OUT_READ || state == OUT_SEND) ? {out_read_slot, out_dim} : {slot, dim};
            always @(posedge clk) begin
                q_r <= qram[{slot, dim}];
                if (q_push && head[0] == HEAD[0]) qram[{head[1], dim}] <= query_half;
                acc_r <= accram[acc_raddr];
                if (pv_valid[4]) accram[{pv_slot[4], pv_addr[4]}] <= result_half;
            end
        end
    endgenerate

    wire [32:0] qwide, accwide;
    gqa_widen wq(q_r, qwide), wa(acc_r, accwide);

    reg [32:0] left, right, pair0, score, delta, product;
    reg [3:0] dot_addr1, dot_addr2;
    reg zero_bucket1, dot_valid1, dot_valid2;

    wire [32:0] cur_max, cur_mass, cur_alpha, cur_beta, out_inverse;
    wire cur_raise;
    wire [31:0] score_ieee, max_ieee;
    wire [32:0] pv_out;

    function automatic [31:0] ordered(input [31:0] x);
        ordered = x[30:0] == 0 ? 32'h80000000 : (x[31] ? ~x : {1'b1, x[30:0]});
    endfunction

    wire score_gt_max = first_key || (ordered(score_ieee) > ordered(max_ieee));

    generate
        if (SLOTS == 1) begin : gen_ctx_1slot
            reg [32:0] maximum, mass, alpha, beta, inverse;
            reg raise;
            assign cur_max     = maximum;
            assign cur_mass    = mass;
            assign cur_alpha   = alpha;
            assign cur_beta    = beta;
            assign out_inverse = inverse;
            assign cur_raise   = raise;
            assign mass_out    = mass;
            always @(posedge clk) begin
                if (state == SCORE) raise <= score_gt_max;
                if (state == DELTA && raise) maximum <= score;
                if (exp_write) begin
                    alpha <= first_key ? 33'b0 : (raise ? exp_result : one);
                    beta  <= raise ? one : exp_result;
                end
                if (state == MASS_ADD && step == 4'd2) mass <= pv_out;
                if (inverse_write) inverse <= inverse_in;
            end
        end else begin : gen_ctx_2slot
            reg [32:0] max0, max1, mass0, mass1, alpha0, alpha1, beta0, beta1, inv0, inv1;
            reg raise0, raise1;
            wire exp_raise = exp_slot ? raise1 : raise0;
            assign cur_max     = slot ? max1 : max0;
            assign cur_mass    = slot ? mass1 : mass0;
            assign cur_alpha   = slot ? alpha1 : alpha0;
            assign cur_beta    = slot ? beta1 : beta0;
            assign out_inverse = head[1] ? inv1 : inv0;
            assign cur_raise   = slot ? raise1 : raise0;
            assign mass_out    = head[1] ? mass1 : mass0;
            always @(posedge clk) begin
                if (state == SCORE) begin
                    if (!slot) raise0 <= score_gt_max;
                    else       raise1 <= score_gt_max;
                end
                if (state == DELTA && cur_raise) begin
                    if (!slot) max0 <= score;
                    else       max1 <= score;
                end
                if (exp_write) begin
                    if (!exp_slot) begin
                        alpha0 <= first_key ? 33'b0 : (exp_raise ? exp_result : one);
                        beta0  <= exp_raise ? one : exp_result;
                    end else begin
                        alpha1 <= first_key ? 33'b0 : (exp_raise ? exp_result : one);
                        beta1  <= exp_raise ? one : exp_result;
                    end
                end
                if (state == MASS_ADD && step == 4'd2) begin
                    if (!slot) mass0 <= pv_out;
                    else       mass1 <= pv_out;
                end
                if (inverse_write) begin
                    if (!head[1]) inv0 <= inverse_in;
                    else          inv1 <= inverse_in;
                end
            end
        end
    endgenerate

    recFNToFN #(8,24) ds(score, score_ieee), dm(cur_max, max_ieee), dd(delta, delta_ieee);

    reg [32:0] ma, mb, aa, ab;
    reg addsub;
    wire [32:0] mul_out, add_out;
    mulRecFN #(8,24) mult(1'b1, ma, mb, 3'b0, mul_out,);
    addRecFN #(8,24) adder(1'b1, addsub, aa, ab, 3'b0, add_out,);

    generate
        if (COUNTER_MEM) begin : gen_counter_mem
            reg [32:0] buckets_lo[0:7], buckets_hi[0:7];
            reg [32:0] lo_rd, hi_rd;
            reg [32:0] red0, red1, red2, red3;
            reg dot_hi2, zero_bucket2;

            wire [2:0] b_raddr = (state == DOT_DRAIN && step == 4'd2) ? 3'd0 :
                                 (state == REDUCE && red_phase == 2'd0) ? {1'b1, red_group} :
                                 (state == REDUCE) ? {1'b0, red_group + 2'd1} :
                                 dot_addr1[2:0];

            always @* begin
                ma = qwide;
                mb = common_key;
                aa = product;
                ab = zero_bucket2 ? 33'b0 : (dot_hi2 ? hi_rd : lo_rd);
                addsub = 1'b0;
                if (state == REDUCE) begin
                    if (step < 4'd12) begin
                        if (red_phase != 2'd2) begin
                            aa = lo_rd;
                            ab = hi_rd;
                        end else begin
                            aa = left;
                            ab = right;
                        end
                    end else if (step == 4'd12) begin
                        aa = red0;
                        ab = red1;
                    end else if (step == 4'd13) begin
                        aa = red2;
                        ab = red3;
                    end else begin
                        aa = pair0;
                        ab = right;
                    end
                end
                if (state == DELTA) begin
                    aa = cur_raise ? cur_max : score;
                    ab = cur_raise ? score : cur_max;
                    addsub = 1'b1;
                end
                if (state == PV || state == PV_DRAIN) begin
                    ma = first_key ? 33'b0 : accwide;
                    mb = cur_alpha;
                end
                if (state == OUT_SEND) begin
                    ma = accwide;
                    mb = out_inverse;
                end
            end

            always @(posedge clk) begin
                lo_rd <= buckets_lo[b_raddr];
                hi_rd <= buckets_hi[b_raddr];
                if (dot_valid1) begin
                    dot_hi2      <= dot_addr1[3];
                    zero_bucket2 <= zero_bucket1;
                end
                if (dot_valid2) begin
                    if (!dot_addr2[3]) buckets_lo[dot_addr2[2:0]] <= add_out;
                    else               buckets_hi[dot_addr2[2:0]] <= add_out;
                end
                if (state == REDUCE) begin
                    if (step < 4'd12) begin
                        if (red_phase == 2'd0) left  <= add_out;
                        if (red_phase == 2'd1) right <= add_out;
                        if (red_phase == 2'd2) begin
                            red0 <= red1;
                            red1 <= red2;
                            red2 <= red3;
                            red3 <= add_out;
                        end
                    end else if (step == 4'd12) pair0 <= add_out;
                    else if (step == 4'd13)     right <= add_out;
                    else if (step == 4'd14)     score <= add_out;
                end
            end
        end else begin : gen_legacy_mux
            reg [32:0] buckets[0:15], reduced[0:3], dot_addend;

            always @* begin
                ma = qwide; mb = common_key; aa = product; ab = dot_addend; addsub = 1'b0;
                if (state == REDUCE) begin
                    if (step < 12) begin
                        case ((step % 3))
                            0: begin aa = buckets[(step/3)];   ab = buckets[8+(step/3)]; end
                            1: begin aa = buckets[4+(step/3)]; ab = buckets[12+(step/3)]; end
                            default: begin aa = left; ab = right; end
                        endcase
                    end else if (step == 12) begin aa = reduced[0]; ab = reduced[1]; end
                    else if (step == 13) begin aa = reduced[2]; ab = reduced[3]; end
                    else if (step == 14) begin aa = pair0; ab = right; end
                    else begin aa = left; ab = right; end
                end
                if (state == DELTA) begin
                    aa = cur_raise ? cur_max : score;
                    ab = cur_raise ? score : cur_max;
                    addsub = 1'b1;
                end
                if (state == PV || state == PV_DRAIN) begin
                    ma = first_key ? 33'b0 : accwide;
                    mb = cur_alpha;
                end
                if (state == OUT_SEND) begin
                    ma = accwide;
                    mb = out_inverse;
                end
            end

            always @(posedge clk) begin
                if (dot_valid1) dot_addend <= zero_bucket1 ? 33'b0 : buckets[dot_addr1];
                if (dot_valid2) buckets[dot_addr2] <= add_out;
                if (state == REDUCE) begin
                    if (step < 12) begin
                        if ((step % 3) == 0) left <= add_out;
                        if ((step % 3) == 1) right <= add_out;
                        if ((step % 3) == 2) reduced[(step/3)] <= add_out;
                    end else if (step == 12) pair0 <= add_out;
                    else if (step == 13) right <= add_out;
                    else if (step == 14) score <= add_out;
                end
            end
        end
    endgenerate

    recFNToFN #(8,24) output_cast(mul_out, out_data);
    wire [15:0] scaled_half;
    gqa_narrow narrow_scaled(mul_out, scaled_half);
    reg [15:0] scaled1;
    reg [32:0] v1;
    wire [32:0] scaled_wide;
    gqa_widen ws(scaled1, scaled_wide);

    // The A53 native compiler contracts S*ms+vs at 0x615e0. Share
    // the PV fused lane while its dimension pipeline is idle.
    wire mass_issue = state == MASS_MUL;
    gqa_fma_pipe pv_fma(clk, mass_issue ? (first_key ? 33'b0 : cur_mass) : v1,
                        mass_issue ? cur_alpha : cur_beta,
                        mass_issue ? cur_beta : scaled_wide, pv_out);
    gqa_narrow final_half(pv_out, result_half);

    integer j;
    always @(posedge clk) begin
        if (!resetn) begin
            pv_valid   <= 5'b0;
            pv_slot    <= 5'b0;
            dot_valid1 <= 1'b0;
            dot_valid2 <= 1'b0;
        end else begin
            dot_valid1 <= dot_push;
            dot_valid2 <= dot_valid1;
            pv_valid   <= {pv_valid[3:0], state == PV};
            pv_slot    <= {pv_slot[3:0], slot};
        end
        dot_addr1    <= dim[3:0];
        zero_bucket1 <= dim < 8'd16;
        dot_addr2    <= dot_addr1;
        if (dot_valid1) product <= mul_out;
        if (state == DELTA) delta <= add_out;
        pv_addr[0] <= dim;
        for (j = 1; j < 5; j = j + 1) pv_addr[j] <= pv_addr[j - 1];
        scaled1 <= scaled_half;
        v1      <= common_v;
    end
endmodule
