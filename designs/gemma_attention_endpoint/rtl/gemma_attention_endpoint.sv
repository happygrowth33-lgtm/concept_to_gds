`default_nettype none
module gemma_attention_endpoint(
    input wire clk,resetn,bram_grant,
    input wire cmd_valid, output wire cmd_ready, input wire [7:0] cmd_op,cmd_layer,cmd_head,
    input wire [9:0] cmd_index, input wire [15:0] cmd_epoch,cmd_position,cmd_first_key,cmd_visible_keys,
    input wire [31:0] cmd_width,cmd_rows,cmd_src0,cmd_src1,cmd_dst,
    output wire retire_valid, input wire retire_ready, output reg retire_fault,
    output reg [9:0] retire_index, output reg [15:0] retire_epoch,retire_position,
    output reg [31:0] retire_read_bytes,retire_write_bytes,
    output wire mem_valid, input wire mem_ready, output wire mem_write,
    output wire [31:0] mem_addr, output reg [127:0] mem_wdata,
    input wire rsp_valid, output wire rsp_ready, input wire rsp_error, input wire [127:0] rsp_data
);
    `include "tensor_layout.svh"
    localparam IDLE=0,START=1,ACTIVE=2,WRITE=3,WRITE_ACK=4,ABORT=5,RETIRE=6;
    localparam R_IDLE=0,R_SEND=1,R_ACK=2;
    reg [2:0] state;
    reg [1:0] reader;
    reg [31:0] query_base,layer_base,destination,request_addr;
    reg [15:0] first_key,key_count;
    reg ring,core_finished,core_fault_seen;
    reg [21:0] fetched,target_beats;
    reg [23:0] fed;
    reg [10:0] produced;
    reg [7:0] write_group;
    wire cmd_ring=cmd_layer!=5 && cmd_layer!=11 && cmd_layer!=17;
    wire [15:0] expected_first=cmd_ring && cmd_position>=512 ? cmd_position-16'd511 : 0;
    wire [32:0] cache_end={1'b0,cmd_src1}+33'd108527616;
    wire [32:0] q_end={1'b0,cmd_src0}+33'd4096, dst_end={1'b0,cmd_dst}+33'd4096;
    wire cache_overlap=({1'b0,cmd_dst}<cache_end && dst_end>{1'b0,cmd_src1});
    wire malformed=cmd_op!=11 || cmd_layer>=18 || cmd_head!=0 || cmd_width!=256 || cmd_rows!=4 ||
        cmd_position>=32768 || cmd_first_key!=expected_first ||
        cmd_visible_keys!=cmd_position-expected_first+16'd1 ||
        (|{cmd_src0[3:0],cmd_src1[3:0],cmd_dst[3:0]}) || cache_overlap ||
        cache_end>33'h100000000 || q_end>33'h100000000 || dst_end>33'h100000000;
    wire [21:0] kv_beat=fetched-22'd256;
    wire [14:0] read_key=first_key[14:0]+kv_beat[20:6];
    wire [31:0] next_address=fetched<256 ? query_base+{20'd0,fetched[7:0],4'b0} :
        layer_base+row_offset(read_key,ring)+{22'd0,kv_beat[5:0],4'b0};
    wire fifo_space,fifo_valid,core_ready,taking_kv,core_valid,core_done,core_fault;
    wire [16:0] core_key;
    wire [31:0] input_data,core_data;
    wire [9:0] core_index;
    wire [17:0] accepted_rows;
    wire [31:0] unused_active,unused_kv,unused_pv,cache_beats;
    wire [23:0] kv_scalar=fed-24'd1024;
    wire [16:0] expected_key={1'b0,first_key}+{1'b0,kv_scalar[23:8]};
    wire stream_order_bad=(fed<1024) ? taking_kv : (!taking_kv || core_key!=expected_key);
    wire order_fault=state==ACTIVE && fifo_valid && core_ready && stream_order_bad;
    wire fifo_take=state==ACTIVE && core_ready && !stream_order_bad;
    wire core_out_ready=state==ACTIVE;
    wire push=(reader==R_ACK) && rsp_valid && !rsp_error && state==ACTIVE;
    gemma_attention_fifo queue(.clk(clk),.clear(!resetn || state==IDLE || state==ABORT),
        .grant(bram_grant),.push(push),.push_data(rsp_data),.space(fifo_space),
        .scalar_valid(fifo_valid),.scalar_ready(fifo_take),.scalar_data(input_data));
    gemma_gqa_attention core(.clk(clk),.resetn(resetn && state!=ABORT),.start(state==START),
        .local_window(ring),.query_position({1'b0,retire_position}),.cache_first({1'b0,first_key}),
        .cache_count({2'b0,key_count}),.in_valid(state==ACTIVE && fifo_valid && !stream_order_bad),
        .in_data(input_data),.in_ready(core_ready),.taking_kv(taking_kv),.key_position(core_key),
        .out_valid(core_valid),.out_ready(core_out_ready),.out_data(core_data),.out_index(core_index),
        .done(core_done),.fault(core_fault),.accepted_rows(accepted_rows),.active_cycles(unused_active),
        .kv_cycles(unused_kv),.pv_cycles(unused_pv),.cache_beats(cache_beats));
    assign cmd_ready=resetn && state==IDLE;
    assign retire_valid=resetn && state==RETIRE;
    assign mem_valid=resetn && (reader==R_SEND || state==WRITE);
    assign mem_write=state==WRITE;
    assign mem_addr=mem_write ? destination+{20'd0,write_group,4'b0} : request_addr;
    assign rsp_ready=resetn && (reader==R_ACK || state==WRITE_ACK);
    always @(posedge clk) begin
        if(!resetn) begin state<=IDLE; reader<=R_IDLE; end
        else begin
            // A read already presented to the memory bridge must drain, including on numerical faults.
            case(reader)
                R_IDLE: if(state==ACTIVE && fetched<target_beats && fifo_space) begin
                    request_addr<=next_address; reader<=R_SEND;
                end
                R_SEND: if(mem_ready) reader<=R_ACK;
                R_ACK: if(rsp_valid) begin
                    reader<=R_IDLE;
                    if(!rsp_error) begin
                        retire_read_bytes<=retire_read_bytes+16; fetched<=fetched+1'b1;
                    end
                end
            endcase
            if(core_done && !core_fault) core_finished<=1;
            if(core_done && core_fault) core_fault_seen<=1;
            case(state)
                IDLE: if(cmd_valid) begin
                    retire_index<=cmd_index; retire_epoch<=cmd_epoch; retire_position<=cmd_position;
                    retire_read_bytes<=0; retire_write_bytes<=0; retire_fault<=malformed;
                    core_finished<=0; core_fault_seen<=0; fetched<=0; fed<=0; produced<=0; write_group<=0;
                    destination<=cmd_dst; query_base<=cmd_src0;
                    layer_base<=cmd_src1+({15'd0,layer_rows_offset(cmd_layer[4:0])}<<10);
                    first_key<=cmd_first_key; key_count<=cmd_visible_keys; ring<=cmd_ring;
                    target_beats<=22'd256+{cmd_visible_keys,6'b0}; state<=malformed ? RETIRE : START;
                end
                START: state<=ACTIVE;
                ACTIVE: begin
                    if(fifo_valid && fifo_take) fed<=fed+1'b1;
                    if(core_valid) begin
                        if({1'b0,core_index}!=produced || produced>=1024 || fetched!=target_beats || reader!=R_IDLE)
                            state<=ABORT;
                        else begin
`ifdef GQA_LEGACY_MEM_MUX
                            mem_wdata[32*produced[1:0]+:32]<=core_data;
`else
                            mem_wdata<={core_data,mem_wdata[127:32]};
`endif
                            produced<=produced+1'b1;
                            if(produced[1:0]==3) state<=WRITE;
                        end
                    end
                    if((reader==R_ACK && rsp_valid && rsp_error) || core_fault_seen || (core_done && core_fault) || order_fault)
                        state<=ABORT;
                end
                WRITE: if(mem_ready) state<=WRITE_ACK;
                WRITE_ACK: if(rsp_valid) begin
                    if(rsp_error) state<=ABORT;
                    else begin
                        retire_write_bytes<=retire_write_bytes+16;
                        write_group<=write_group+1'b1;
                        if(core_fault_seen || (core_done && core_fault)) state<=ABORT;
                        else if(produced!=1024) state<=ACTIVE;
                        else if(!core_finished || accepted_rows!={2'b0,key_count} ||
                            cache_beats!={8'b0,key_count,8'b0} || fed!={target_beats,2'b0}) state<=ABORT;
                        else state<=RETIRE;
                    end
                end
                ABORT: begin retire_fault<=1; if(reader==R_IDLE) state<=RETIRE; end
                RETIRE: if(retire_ready) state<=IDLE;
                default: state<=ABORT;
            endcase
        end
    end
endmodule
`default_nettype wire
