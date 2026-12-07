`default_nettype none
// Single-token FFN with a shared Q40 projection lane. The native block
// stream orders input, gate weight rows, up rows, then down rows.
module gemma_fused_ffn #(parameter ROM_FILE="gelu.hex", parameter COMPACT_ROM=0,
    parameter GROUPS_FILE="gelu_groups.hex", parameter SHAPES_FILE="gelu_shapes.hex") (
    input wire clk, resetn, start,
    input wire s_valid, output wire s_ready, input wire [271:0] s_block,
    output wire busy, output reg done, output wire fault,
    output wire m_valid, output wire [9:0] m_row, output wire signed [63:0] m_q40,
    output wire bridge_valid, output wire [271:0] bridge_block
);
    localparam IDLE=0,LOAD=1,GATE=2,GATE_END=3,UP=4,UP_END=5,
               PAIR_READ=6,PAIR_SEND=7,BRIDGE_END=8,DOWN=9,DOWN_END=10;
    reg [3:0] state;
    reg [5:0] block_index;
    reg [10:0] row_index, pair_index;
    reg [5:0] rounded_index;
    wire accepting_start=resetn && state==IDLE && start;
    assign busy=state!=IDLE;
    assign s_ready=resetn && (state==LOAD || state==GATE || state==UP || state==DOWN);
    wire transfer=s_valid && s_ready;
    wire accepting_weight=transfer && state!=LOAD;
    wire last_block=block_index==(state==DOWN ? 6'd63 : 6'd19);
    wire last_row=row_index==(state==DOWN ? 11'd639 : 11'd2047);
    // One synchronous RAM read aligns native activation and weight records.
    reg [271:0] input_blocks[0:19], hidden_blocks[0:63];
    reg [271:0] act_in, act_hidden, weight;
    reg lane_input_valid,lane_input_last,use_hidden;
    reg [10:0] lane_row_input;
    always @(posedge clk) begin
        if (transfer && state==LOAD) input_blocks[block_index[4:0]]<=s_block;
        if (bridge_valid) hidden_blocks[rounded_index]<=bridge_block;
        if (accepting_weight) begin
            if (state==DOWN) act_hidden<=hidden_blocks[block_index];
            else act_in<=input_blocks[block_index[4:0]];
            weight<=s_block;
            use_hidden<=state==DOWN;
            lane_input_last<=last_block;
            lane_row_input<=row_index;
        end
        lane_input_valid<=resetn && accepting_weight;
    end
    wire [271:0] act=use_hidden ? act_hidden : act_in;
    function automatic [17:0] decode_scale(input [15:0] h);
        begin
            decode_scale={(&h[14:10]),h[15],(|h[14:10]) ? h[14:10] : 5'd1,
                          (|h[14:10]),h[9:0]};
        end
    endfunction
    wire lane_valid;
    wire [1:0] flags;
    wire [31:0] lane_row;
    wire signed [63:0] lane_value;
    prefill_ws_q40_lane lane(.clk(clk),.resetn(resetn),.clear_state(accepting_start),
        .in_valid(lane_input_valid),.in_last(lane_input_last),.in_row_idx({21'd0,lane_row_input}),
        .in_tok_idx(6'd0),.weights(weight[271:16]),.wscale(decode_scale(weight[15:0])),
        .activations(act[271:16]),.xscale(decode_scale(act[15:0])),.m_valid(lane_valid),
        .m_row_idx(lane_row),.m_tok_idx(),.m_value(lane_value),.flags(flags),.pipe_busy());
    reg [63:0] gates[0:2047], ups[0:2047];
    reg [63:0] gate_pair,up_pair;
    always @(posedge clk) begin
        if (lane_valid && (state==GATE || state==GATE_END)) gates[lane_row[10:0]]<=lane_value;
        if (lane_valid && (state==UP || state==UP_END)) ups[lane_row[10:0]]<=lane_value;
        if (state==PAIR_READ) begin gate_pair<=gates[pair_index]; up_pair<=ups[pair_index]; end
    end
    wire bridge_ready,bridge_fault;
    gemma_ffn_bridge #(.ROM_FILE(ROM_FILE),.COMPACT_ROM(COMPACT_ROM),
        .GROUPS_FILE(GROUPS_FILE),.SHAPES_FILE(SHAPES_FILE)) bridge(.clk(clk),.resetn(resetn && !accepting_start),
        .pair_valid(state==PAIR_SEND),.pair_ready(bridge_ready),.gate_q40(gate_pair),.up_q40(up_pair),
        .block_valid(bridge_valid),.block_ready(1'b1),.block_data(bridge_block),.fault(bridge_fault));
    assign fault=(|flags) || bridge_fault;
    assign m_valid=resetn && lane_valid && (state==DOWN || state==DOWN_END);
    assign m_row=lane_row[9:0];
    assign m_q40=lane_value;
    always @(posedge clk) begin
        if (!resetn) begin state<=IDLE; done<=0; row_index<=0; block_index<=0; pair_index<=0; rounded_index<=0; end
        else begin
            done<=0;
            if (bridge_valid) rounded_index<=rounded_index+1'b1;
            case (state)
                IDLE: if (start) begin block_index<=0; row_index<=0; pair_index<=0; rounded_index<=0; state<=LOAD; end
                LOAD: if (transfer) begin
                    if (block_index==19) begin block_index<=0; state<=GATE; end
                    else block_index<=block_index+1'b1;
                end
                GATE,UP,DOWN: if (transfer) begin
                    if (last_block) begin
                        block_index<=0;
                        row_index<=row_index+1'b1;
                        if (last_row) state<=state==GATE ? GATE_END : state==UP ? UP_END : DOWN_END;
                    end else block_index<=block_index+1'b1;
                end
                GATE_END: if (lane_valid && lane_row==2047) begin row_index<=0; state<=UP; end
                UP_END: if (lane_valid && lane_row==2047) state<=PAIR_READ;
                PAIR_READ: state<=PAIR_SEND;
                PAIR_SEND: if (bridge_ready) begin
                    pair_index<=pair_index+1'b1;
                    state<=pair_index==2047 ? BRIDGE_END : PAIR_READ;
                end
                BRIDGE_END: if (bridge_valid && rounded_index==63) begin row_index<=0; block_index<=0; state<=DOWN; end
                DOWN_END: if (lane_valid && lane_row==639) begin done<=1; state<=IDLE; end
                default: state<=IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
