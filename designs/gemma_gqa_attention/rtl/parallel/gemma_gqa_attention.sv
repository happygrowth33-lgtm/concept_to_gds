module gemma_gqa_attention #(
`ifdef GQA_TWO_LANE_SHARE
    parameter LANES = 2,
`else
    parameter LANES = 4,
`endif
`ifdef GQA_LEGACY_MEM_MUX
    parameter COUNTER_MEM = 0
`else
    parameter COUNTER_MEM = 1
`endif
)(
    input wire clk, resetn, start, local_window,
    input wire [16:0] query_position, cache_first,
    input wire [17:0] cache_count,
    input wire in_valid,
    input wire [31:0] in_data,
    output wire in_ready, taking_kv,
    output reg [16:0] key_position,
    output wire out_valid,
    input wire out_ready,
    output wire [31:0] out_data,
    output wire [9:0] out_index,
    output reg done, fault,
    output reg [17:0] accepted_rows,
    output reg [31:0] active_cycles, kv_cycles, pv_cycles, cache_beats
);
    `include "gqa_states.vh"
    localparam SLOTS = (LANES == 2) ? 2 : 1;

    reg [4:0] state;
    reg [7:0] dim;
    reg [1:0] head, exp_rx;
    reg [3:0] step;
    reg [1:0] red_phase, red_group;
    reg slot;
    reg [2:0] exp_count;
    reg [16:0] last;

    wire [16:0] first = local_window && query_position > 511 ? query_position - 17'd511 : 17'd0;
    wire [18:0] cache_end = {2'b0, cache_first} + {1'b0, cache_count};
    assign in_ready = resetn && (state == QUERY || state == KV);
    assign taking_kv = state == KV;

    // Outputs from out-of-contract magnitude inputs can overflow the native
    // binary16 accumulator even when every input is finite.
    wire result_nonfinite = out_data[30:23] == 8'hff;
    assign out_valid = resetn && state == OUT_SEND && !result_nonfinite;
    assign out_index = {head, dim};

    wire q_push = in_ready && in_valid && state == QUERY;
    wire kv_push = in_ready && in_valid && state == KV;
    wire dot_push = kv_push || (LANES == 2 && state == KV2);
    wire first_key = accepted_rows == 0;

    wire [32:0] qrec, krec, vrec, exp_rec, one, div_result;
    wire [15:0] qhalf;
    fNToRecFN #(8,24) qr(in_data, qrec);
    generate
        if (COUNTER_MEM) begin : gen_top_const_one
            assign one = 33'h080000000;
        end else begin : gen_top_hf_one
            fNToRecFN #(8,24) onen(32'h3f800000, one);
        end
    endgenerate
    gqa_narrow qn(qrec, qhalf);

    wire [15:0] key_half, value_half;
    generate
        if (LANES == 4) begin : gen_kv_4lane
            reg [15:0] key1;
            (* ram_style="block" *) reg [15:0] vram[0:255];
            reg [15:0] value1;
            always @(posedge clk) begin
                if (kv_push) begin
                    key1 <= in_data[15:0];
                    vram[dim] <= in_data[31:16];
                end
                value1 <= vram[dim];
            end
            assign key_half   = key1;
            assign value_half = value1;
        end else begin : gen_kv_2lane
            reg [15:0] key1;
            (* ram_style="block" *) reg [31:0] kvram[0:255];
            reg [31:0] kv_r;
            reg use_kram;
            always @(posedge clk) begin
                if (kv_push) begin
                    key1 <= in_data[15:0];
                    kvram[dim] <= in_data;
                end
                kv_r <= kvram[dim];
                use_kram <= (state == KV2);
            end
            assign key_half   = use_kram ? kv_r[15:0] : key1;
            assign value_half = kv_r[31:16];
        end
    endgenerate

    gqa_widen wk(key_half, krec), wv(value_half, vrec);

    wire [31:0] deltas[0:LANES-1], outs[0:LANES-1];
    wire [32:0] masses[0:LANES-1];
    wire exp_ready, exp_valid, div_ready, div_valid;
    wire [31:0] exp_value;

    wire [31:0] exp_delta = (LANES == 2) ? deltas[head[0]] : deltas[head];
    wire [32:0] div_mass  = (LANES == 2) ? masses[head[0]] : masses[head];

    `ifdef GQA_FOLDED_EXP
    kv_exp_neg_f32_folded exponent(
    `else
    kv_exp_neg_f32 exponent(
    `endif
        clk, !resetn, state == EXP_SEND, exp_ready,
        first_key ? 32'hff800000 : exp_delta, exp_valid, 1'b1, exp_value);

    fNToRecFN #(8,24) exp_decode(exp_value, exp_rec);
    divSqrtRecFN_small #(8,24,0) divide(resetn, clk, 1'b1, div_ready, state == DIV_SEND,
        1'b0, one, div_mass, 3'b0, div_valid,, div_result,);

    // A synchronous read for the next scalar occurs only on a transfer.
    // Holding out_ready low repeatedly addresses the currently presented word.
    `ifdef GQA_OUTPUT_LOOKAHEAD
    wire [9:0] out_read_idx = (state == OUT_SEND && out_ready) ? ({head, dim} + 10'd1) : {head, dim};
    `else
    wire [9:0] out_read_idx = {head, dim};
    `endif
    wire [7:0] out_read_addr = out_read_idx[7:0];
    wire       out_read_slot = out_read_idx[9];

    genvar h;
    generate
        for (h = 0; h < LANES; h = h + 1) begin : lanes
            wire lane_exp_wr = (LANES == 2) ? (exp_valid && exp_rx[0] == h[0]) : (exp_valid && exp_rx == h);
            wire lane_div_wr = (LANES == 2) ? (div_valid && head[0] == h[0])   : (div_valid && head == h);
            gqa_lane #(.HEAD(h), .SLOTS(SLOTS), .COUNTER_MEM(COUNTER_MEM)) lane(
                .clk(clk), .resetn(resetn), .state(state), .dim(dim), .head(head),
                .step(step), .red_phase(red_phase), .red_group(red_group),
                .slot(slot), .exp_slot(exp_rx[1]), .out_read_slot(out_read_slot),
                .q_push(q_push), .dot_push(dot_push), .first_key(first_key),
                .query_half(qhalf), .common_key(krec), .common_v(vrec),
                .exp_result(exp_rec), .inverse_in(div_result),
                .exp_write(lane_exp_wr), .inverse_write(lane_div_wr),
                .out_dim(out_read_addr),
                .delta_ieee(deltas[h]), .out_data(outs[h]), .mass_out(masses[h])
            );
        end
    endgenerate

    assign out_data = (LANES == 2) ? outs[head[0]] : outs[head];

    wire [2:0] next_exp_count = exp_count + (exp_valid ? 3'd1 : 3'd0);

    always @(posedge clk) begin
        if (!resetn) begin
            state <= IDLE; done <= 0; fault <= 0; dim <= 0; head <= 0;
            step <= 0; red_phase <= 0; red_group <= 0;
            slot <= 0; exp_rx <= 0; exp_count <= 0;
            accepted_rows <= 0; active_cycles <= 0; kv_cycles <= 0; pv_cycles <= 0; cache_beats <= 0;
        end else begin
            done <= 0;
            if (state != IDLE) active_cycles <= active_cycles + 1;
            if (state == KV || state == KV2 || state == DOT_DRAIN) kv_cycles <= kv_cycles + 1;
            if (state == PV || state == PV_DRAIN) pv_cycles <= pv_cycles + 1;
            if (kv_push) cache_beats <= cache_beats + 1;
            if (exp_valid) begin
                exp_rx    <= exp_rx + 2'd1;
                exp_count <= exp_count + 3'd1;
            end
            case (state)
                IDLE: if (start) begin
                    fault <= 0; dim <= 0; head <= 0; accepted_rows <= 0;
                    step <= 0; red_phase <= 0; red_group <= 0;
                    slot <= 0; exp_rx <= 0; exp_count <= 0;
                    active_cycles <= 0; kv_cycles <= 0; pv_cycles <= 0; cache_beats <= 0;
                    if (cache_first > first || {2'b0, query_position} >= cache_end || cache_end > 131072) begin
                        done <= 1; fault <= 1;
                    end else begin
                        key_position <= first; last <= query_position; state <= QUERY;
                    end
                end
                QUERY: if (q_push) begin
                    if (qhalf[14:10] == 31) begin
                        state <= IDLE; fault <= 1; done <= 1;
                    end else begin
                        dim <= dim + 8'd1;
                        if (dim == 8'd255) begin
                            head <= head + 2'd1;
                            if (head == 2'd3) begin
                                slot <= 1'b0;
                                state <= KV;
                            end
                        end
                    end
                end
                KV: if (kv_push) begin
                    if (in_data[30:26] == 31 || in_data[14:10] == 31) begin
                        state <= IDLE; fault <= 1; done <= 1;
                    end else begin
                        dim <= dim + 8'd1;
                        if (dim == 8'd255) begin
                            state <= DOT_DRAIN; step <= 0;
                        end
                    end
                end
                KV2: begin
                    dim <= dim + 8'd1;
                    if (dim == 8'd255) begin
                        state <= DOT_DRAIN; step <= 0;
                    end
                end
                DOT_DRAIN: if (step == 4'd2) begin
                    state <= REDUCE; step <= 0; red_phase <= 0; red_group <= 0;
                end else step <= step + 4'd1;
                REDUCE: begin
                    if (step < 4'd12) begin
                        if (red_phase == 2'd2) begin
                            red_phase <= 2'd0;
                            red_group <= red_group + 2'd1;
                        end else red_phase <= red_phase + 2'd1;
                    end
                    if (step == 4'd14) begin
                        state <= SCORE; step <= 0;
                    end else step <= step + 4'd1;
                end
                SCORE: state <= DELTA;
                DELTA: begin
                    if (LANES == 2) begin
                        head <= {slot, 1'b0};
                        state <= EXP_SEND;
                    end else begin
                        head <= 0; exp_rx <= 0; exp_count <= 0; state <= EXP_SEND;
                    end
                end
                EXP_SEND: if (exp_ready) begin
                    if (LANES == 2) begin
                        if (!head[0]) begin
                            head <= {slot, 1'b1};
                        end else if (!slot) begin
                            slot  <= 1'b1;
                            dim   <= 8'd0;
                            state <= KV2;
                        end else begin
                            slot  <= 1'b0;
                            dim   <= 8'd0;
                            state <= (next_exp_count >= 3'd2) ? MASS_MUL : EXP_WAIT;
                        end
                    end else begin
                        head <= head + 2'd1;
                        if (head == 2'd3) state <= EXP_WAIT;
                    end
                end
                EXP_WAIT: begin
                    if (LANES == 2) begin
                        if ((!slot && next_exp_count >= 3'd2) || (slot && next_exp_count == 3'd4))
                            state <= MASS_MUL;
                    end else begin
                        if (exp_valid && exp_rx == 2'd3) state <= MASS_MUL;
                    end
                end
                MASS_MUL: begin state <= MASS_ADD; step <= 0; end
                MASS_ADD: if (step == 4'd2) begin
                    state <= PV; dim <= 0;
                end else step <= step + 4'd1;
                PV: begin
                    dim <= dim + 8'd1;
                    if (dim == 8'd255) begin
                        state <= PV_DRAIN; step <= 0;
                    end
                end
                PV_DRAIN: if (step == 4'd4) begin
                    if (LANES == 2 && !slot) begin
                        slot  <= 1'b1;
                        dim   <= 8'd0;
                        state <= (next_exp_count == 3'd4) ? MASS_MUL : EXP_WAIT;
                    end else begin
                        accepted_rows <= accepted_rows + 18'd1;
                        slot      <= 1'b0;
                        exp_rx    <= 2'd0;
                        exp_count <= 3'd0;
                        if (key_position == last) begin
                            head <= 0; dim <= 0; state <= DIV_SEND;
                        end else begin
                            key_position <= key_position + 17'd1; dim <= 0; state <= KV;
                        end
                    end
                end else step <= step + 4'd1;
                DIV_SEND: if (div_ready) state <= DIV_WAIT;
                DIV_WAIT: if (div_valid) begin
                    head <= head + 2'd1;
                    state <= head == 2'd3 ? OUT_READ : DIV_SEND;
                end
                OUT_READ: state <= OUT_SEND;
                OUT_SEND: if (result_nonfinite) begin
                    state <= IDLE; done <= 1; fault <= 1;
                end else if (out_ready) begin
                    dim <= dim + 8'd1;
                    if (head == 2'd3 && dim == 8'd255) begin
                        state <= IDLE; done <= 1;
                    end else begin
                        if (dim == 8'd255) head <= head + 2'd1;
                        `ifdef GQA_OUTPUT_LOOKAHEAD
                        state <= OUT_SEND;
                        `else
                        state <= OUT_READ;
                        `endif
                    end
                end
                default: begin state <= IDLE; done <= 1; fault <= 1; end
            endcase
        end
    end

`ifdef FORMAL
    reg past_valid = 0;
    always @(posedge clk) begin
        past_valid <= 1;
        if (!past_valid) assume(!resetn);
        if (past_valid && $past(!resetn)) begin
            assert(state == IDLE && !done && !fault && accepted_rows == 0);
        end
        assert(!(in_ready && out_valid));
        if (state == KV2) assert(!in_ready && !taking_kv && !out_valid);
        if (!resetn) assert(!in_ready && !out_valid);
        if (past_valid && resetn && $past(resetn)) begin
            if ($past(out_valid && !out_ready)) begin
                assert(state == OUT_SEND && $stable(out_index) && $stable(accepted_rows));
            end
            if ($past(state == KV && !in_valid)) begin
                assert(state == KV && $stable(dim) && $stable(key_position));
            end
            if ($past(state == QUERY && !in_valid)) begin
                assert(state == QUERY && $stable(dim) && $stable(head));
            end
            if ($past(state != IDLE)) begin
                assert(active_cycles == $past(active_cycles) + 1);
                assert(cache_beats == $past(cache_beats) + $past(kv_push));
            end
            if ($past(state == IDLE && start && (cache_first > first || {2'b0, query_position} >= cache_end || cache_end > 131072)))
                assert(done && fault && state == IDLE);
        end
    end
`endif
endmodule
