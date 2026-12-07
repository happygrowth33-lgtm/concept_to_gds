// Hold four-way striped gate and up rows and feed channel-ordered pairs to the
// frozen GEGLU/Q8 bridge. Port p owns global rows p*512 .. p*512+511.
//
// Each 32-row Q8 block is independent, so blocks are taken round-robin across
// the four shards while the up matrix is still streaming: block j of shard p
// needs only the first 32*(j+1) up rows of port p. Finished blocks wait in a
// staging memory because the lanes still hold the 640-wide input activation.
// After the up phase they are copied in block order into every lane.
module gemma_ffn_pairs #(
    parameter GROUPS_FILE="gelu_groups.hex", parameter SHAPES_FILE="gelu_shapes.hex"
) (
    input wire clk,resetn,clear,
    input wire capture_gate,capture_up,
    input wire [3:0] score_valid,input wire [67:0] local_row,input wire [127:0] score_data,
    // run: up rows counted by local_row are stored. commit: lanes are idle.
    input wire run,commit,
    output wire hidden_valid,output wire [5:0] hidden_index,output wire [271:0] hidden_block,
    output wire done,output wire fault
);
    localparam IDLE=0,FETCH=1,OFFER=2;
    reg [1:0] state;
    reg [6:0] slot,staged,copied;
    reg [4:0] lane;
    wire [1:0] shard=slot[1:0];
    wire [8:0] at={slot[5:2],lane};
    wire [16:0] stored=local_row[shard*17+:17];
    wire available=stored>{8'd0,at};
    wire [31:0] gate_q[0:3],up_q[0:3];
    genvar p;
    for(p=0;p<4;p=p+1) begin: bank
        (* ram_style="block" *) reg [31:0] gate[0:511];
        (* ram_style="block" *) reg [31:0] up[0:511];
        reg [31:0] gate_r,up_r;
        wire [8:0] row=local_row[p*17+:9];
        wire take=score_valid[p] && local_row[p*17+9+:8]==0;
        always @(posedge clk) begin
            if(capture_gate && take) gate[row]<=score_data[p*32+:32];
            if(capture_up && take) up[row]<=score_data[p*32+:32];
            if(state==FETCH) begin gate_r<=gate[at];up_r<=up[at];end
        end
        assign gate_q[p]=gate_r; assign up_q[p]=up_r;
    end
    wire pair_ready,block_valid;
    wire [271:0] block;
    gemma_ffn_fp32_bridge #(.COMPACT_ROM(1),.GROUPS_FILE(GROUPS_FILE),.SHAPES_FILE(SHAPES_FILE)) bridge(
        .clk(clk),.resetn(resetn && !clear),.pair_valid(state==OFFER),.pair_ready(pair_ready),
        .gate_f32(gate_q[shard]),.up_f32(up_q[shard]),
        .block_valid(block_valid),.block_ready(1'b1),.block_data(block),.fault(fault));
    // The bridge emits a block before it accepts the next pair, in feed order.
    (* ram_style="distributed" *) reg [271:0] hidden[0:63];
    wire staging=block_valid && !staged[6];
    always @(posedge clk) if(staging) hidden[{staged[1:0],staged[5:2]}]<=block;
    // An overflowed block scale ends the command before the lanes are loaded.
    assign hidden_valid=commit && staged[6] && !copied[6] && !fault;
    assign hidden_index=copied[5:0];
    assign hidden_block=hidden[copied[5:0]];
    assign done=copied[6] || (staged[6] && fault);
    always @(posedge clk) begin
        if(!resetn || clear) begin state<=IDLE;slot<=0;lane<=0;staged<=0;copied<=0;end
        else begin
            if(staging) staged<=staged+1'b1;
            if(hidden_valid) copied<=copied+1'b1;
            case(state)
                IDLE: if(run && !slot[6] && available) state<=FETCH;
                FETCH: state<=OFFER;
                OFFER: if(pair_ready) begin
                    lane<=lane+1'b1;
                    if(lane==31) slot<=slot+1'b1;
                    state<=IDLE;
                end
                default: state<=IDLE;
            endcase
        end
    end
`ifdef FORMAL
    // Sequencing invariants; the bridge is an unconstrained stub in formal/ffn_pairs.sv.
    // The head raises run for one contiguous window per command (up phase, then the idle wait).
    reg ran,fell;
    always @(posedge clk) begin
        if(!resetn || clear) begin ran<=0;fell<=0;end
        else begin
            if(run) ran<=1;
            if(ran && !run) fell<=1;
        end
        if(resetn && !clear) begin
            assume(!(fell && run));
            assert(state!=3 && slot<=64 && staged<=64 && copied<=64);
            if(!ran) assert(state==IDLE);
            // Only a stored up row is ever offered, and never after the last block.
            if(state!=IDLE) assert(!slot[6]);
            if(state!=IDLE && run) assert(available);
            // Lanes are loaded only when idle, only from a complete fault-free set, in block order.
            if(hidden_valid) assert(commit && staged==64 && !fault && hidden_index==copied[5:0]);
            if(copied!=0) assert(staged==64);
            if(done) assert(staged==64 && (copied==64 || fault));
        end
    end
`endif
endmodule
