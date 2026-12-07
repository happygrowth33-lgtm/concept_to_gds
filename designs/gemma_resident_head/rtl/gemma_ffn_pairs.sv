// Hold four-way striped gate and up rows, then replay channel-ordered pairs to
// the frozen GEGLU/Q8 bridge. Port p owns global rows p*512 .. p*512+511.
module gemma_ffn_pairs #(
    parameter GROUPS_FILE="gelu_groups.hex", parameter SHAPES_FILE="gelu_shapes.hex"
) (
    input wire clk,resetn,clear,
    input wire capture_gate,capture_up,
    input wire [3:0] score_valid,input wire [67:0] local_row,input wire [127:0] score_data,
    input wire run,
    output wire hidden_valid,output wire [5:0] hidden_index,output wire [271:0] hidden_block,
    output wire done,output wire fault
);
    localparam IDLE=0,FETCH=1,OFFER=2;
    reg [1:0] state;
    reg [11:0] row;
    reg [6:0] blocks;
    wire [31:0] gate_q[0:3],up_q[0:3];
    genvar p;
    for(p=0;p<4;p=p+1) begin: bank
        (* ram_style="block" *) reg [31:0] gate[0:511];
        (* ram_style="block" *) reg [31:0] up[0:511];
        reg [31:0] gate_r,up_r;
        wire [8:0] at=local_row[p*17+:9];
        wire take=score_valid[p] && local_row[p*17+9+:8]==0;
        always @(posedge clk) begin
            if(capture_gate && take) gate[at]<=score_data[p*32+:32];
            if(capture_up && take) up[at]<=score_data[p*32+:32];
            if(state==FETCH) begin gate_r<=gate[row[8:0]];up_r<=up[row[8:0]];end
        end
        assign gate_q[p]=gate_r; assign up_q[p]=up_r;
    end
    wire pair_ready;
    wire pair_valid=state==OFFER;
    gemma_ffn_fp32_bridge #(.COMPACT_ROM(1),.GROUPS_FILE(GROUPS_FILE),.SHAPES_FILE(SHAPES_FILE)) bridge(
        .clk(clk),.resetn(resetn && !clear),.pair_valid(pair_valid),.pair_ready(pair_ready),
        .gate_f32(gate_q[row[10:9]]),.up_f32(up_q[row[10:9]]),
        .block_valid(hidden_valid),.block_ready(1'b1),.block_data(hidden_block),.fault(fault));
    assign hidden_index=blocks[5:0];
    assign done=blocks==64;
    always @(posedge clk) begin
        if(!resetn || clear) begin state<=IDLE;row<=0;blocks<=0;end
        else begin
            if(hidden_valid && !done) blocks<=blocks+1'b1;
            case(state)
                IDLE: if(run && row!=2048) state<=FETCH;
                FETCH: state<=OFFER;
                OFFER: if(pair_ready) begin row<=row+1'b1;state<=IDLE;end
                default: state<=IDLE;
            endcase
        end
    end
endmodule
