`default_nettype none
module gemma_exact_ffn #(
    parameter ENABLE_PROJECTION=0,
    parameter GROUPS_FILE="gelu_groups.hex", parameter SHAPES_FILE="gelu_shapes.hex"
) (
    input wire clk, resetn, start, projection_only,
    input wire [6:0] projection_blocks, input wire [12:0] projection_rows,
    input wire s_valid, output wire s_ready, input wire [271:0] s_block,
    output wire busy, output reg done, output wire fault,
    output wire m_valid, input wire m_ready, output wire [11:0] m_row, output wire [31:0] m_f32,
    output wire bridge_valid, output wire [271:0] bridge_block
);
    localparam IDLE=0, LOAD=1, GATE=2, UP=3, FLUSH=4, DOWN=5, PROJECT=6;
    reg [2:0] state;
    reg [5:0] block_index,hidden_index;
    reg [11:0] row;
    wire single_projection=ENABLE_PROJECTION && projection_only;
    wire launch=resetn && state==IDLE && start;
    wire weight_phase=state==GATE || state==UP || state==DOWN || state==PROJECT;
    wire core_ready,core_valid,core_retire;
    wire [31:0] score;
    wire bridge_ready;
    reg pair_pending;
    reg [31:0] gate_q,up_q;
    (* ram_style="block" *) reg [31:0] gates[0:2047];
    localparam INPUT_DEPTH=ENABLE_PROJECTION ? 64 : 20;
    reg [271:0] input_blocks[0:INPUT_DEPTH-1],hidden_blocks[0:63];
    wire [271:0] activation=state==DOWN ? hidden_blocks[block_index] : input_blocks[ENABLE_PROJECTION ? block_index : {1'b0,block_index[4:0]}];
    wire last_block=single_projection ? ({1'b0,block_index}+7'd1==projection_blocks) : block_index==(state==DOWN ? 6'd63 : 6'd19);
    assign s_ready=resetn && (state==LOAD || (weight_phase && core_ready));
    assign busy=state!=IDLE;
    assign m_valid=resetn && (state==DOWN || state==PROJECT) && core_valid;
    assign m_row=row;
    assign m_f32=score;
    // The single pending gate/up pair cushions normal projection production;
    // the row engine retains a finished up row when the quantizer temporarily fills.
    wire row_ready=(state==DOWN || state==PROJECT) ? m_ready : state==UP ? (!pair_pending || bridge_ready) : state==GATE;
    assign core_retire=core_valid && row_ready;
    gemma_q8_exact #(.ROW_OVERLAP(0)) projection(.clk(clk),.rst(!resetn || launch),.in_valid(s_valid && weight_phase),
        .in_ready(core_ready),.in_last(last_block),.weight_block(s_block),.activation_block(activation),
        .out_valid(core_valid),.out_ready(row_ready),.out_f32(score));
    gemma_ffn_fp32_bridge #(.COMPACT_ROM(1),.GROUPS_FILE(GROUPS_FILE),.SHAPES_FILE(SHAPES_FILE)) bridge
        (.clk(clk),.resetn(resetn && !launch),.pair_valid(pair_pending),.pair_ready(bridge_ready),
         .gate_f32(gate_q),.up_f32(up_q),.block_valid(bridge_valid),.block_ready(1'b1),
         .block_data(bridge_block),.fault(fault));
    always @(posedge clk) begin
        if (resetn && state==LOAD && s_valid) input_blocks[ENABLE_PROJECTION ? block_index : {1'b0,block_index[4:0]}]<=s_block;
        if (bridge_valid) hidden_blocks[hidden_index]<=bridge_block;
        if (core_retire && state==GATE) gates[row[10:0]]<=score;
        if (core_retire && state==UP) begin gate_q<=gates[row[10:0]]; up_q<=score; end
    end
    always @(posedge clk) begin
        if (!resetn) begin
            state<=IDLE; block_index<=0; row<=0; hidden_index<=0; done<=0; pair_pending<=0;
        end else begin
            done<=0;
            if (pair_pending && bridge_ready) pair_pending<=0;
            if (core_retire && state==UP) pair_pending<=1;
            if (s_valid && s_ready) block_index<=last_block ? 0 : block_index+1'b1;
            if (bridge_valid) hidden_index<=hidden_index+1'b1;
            if (core_retire) row<=row+1'b1;
            case (state)
                IDLE: if (start) begin state<=LOAD; block_index<=0; row<=0; hidden_index<=0; pair_pending<=0; end
                LOAD: if (s_valid && last_block) state<=single_projection ? PROJECT : GATE;
                PROJECT: if (core_retire && {1'b0,row}+13'd1==projection_rows) begin state<=IDLE; done<=1; end
                GATE: if (core_retire && row==2047) begin state<=UP; row<=0; end
                UP: if (core_retire && row==2047) begin state<=FLUSH; row<=0; end
                FLUSH: if (bridge_valid && hidden_index==63) state<=DOWN;
                DOWN: if (core_retire && row==639) begin state<=IDLE; done<=1; end
                default: state<=IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
