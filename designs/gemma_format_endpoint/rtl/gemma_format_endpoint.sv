`default_nettype none
// One resident command, one outstanding aligned memory transaction. Writes are
// serialized with input reads; an accepted write retires only after its reply.
module gemma_format_endpoint (
    input wire clk, resetn,
    input wire cmd_valid, output wire cmd_ready, input wire [7:0] cmd_op,
    input wire [9:0] cmd_index, input wire [15:0] cmd_epoch, cmd_position,
    input wire [31:0] cmd_width, cmd_src0, cmd_src1, cmd_dst,
    output wire retire_valid, input wire retire_ready, output reg retire_fault,
    output reg [9:0] retire_index, output reg [15:0] retire_epoch, retire_position,
    output reg [31:0] retire_read_bytes, retire_write_bytes,
    output wire mem_valid, input wire mem_ready, output wire mem_write,
    output wire [31:0] mem_addr, output wire [127:0] mem_wdata,
    input wire rsp_valid, output wire rsp_ready, input wire rsp_error,
    input wire [127:0] rsp_data
);
    localparam PACK=8'd5, CONVERT=8'd7;
    typedef enum logic [3:0] {IDLE, INIT, CHOOSE, READ_REQ, READ_ACK,
        PACK_SCALARS, CONVERT_PAIR, WRITE_REQ, WRITE_ACK, FAIL, FINISH} state_t;
    state_t state;
    reg pack_job;
    reg [31:0] src,dst;
    reg [14:0] read_left,write_left;
    reg [127:0] input_word, output_word;
    reg [1:0] lane;
    reg upper_pair;

    wire width_ok=cmd_width==640 || cmd_width==1024 || cmd_width==2048 ||
                  (cmd_op==CONVERT && cmd_width==256);
    // Sized arithmetic only feeds the accepted descriptor when width_ok holds.
    wire [14:0] read_size=cmd_op==PACK ? {1'b0,cmd_width[11:0],2'b0} :
                                          {cmd_width[11:0],3'b0};
    wire [11:0] q8_size={cmd_width[11:5],5'b0}+{4'b0,cmd_width[11:5],1'b0};
    wire [14:0] write_size=cmd_op==PACK ? ({3'd0,q8_size}+15'd15)&15'h7ff0 :
                                           {1'b0,cmd_width[11:0],2'b0};
    wire [32:0] source_end={1'b0,cmd_src0}+{18'd0,read_size};
    wire [32:0] dest_end={1'b0,cmd_dst}+{18'd0,write_size};
    wire descriptor_ok=(cmd_op==PACK || cmd_op==CONVERT) && width_ok &&
        cmd_src0[3:0]==0 && cmd_dst[3:0]==0 &&
        source_end<=33'h080000000 && dest_end<=33'h080000000 &&
        (source_end<={1'b0,cmd_dst} || dest_end<={1'b0,cmd_src0});

    wire pack_reset=!resetn || state==INIT || state==FAIL;
    wire scalar_ready,block_valid,block_ready,block_last,block_error;
    wire [271:0] block;
    wire word_valid,word_ready,word_last;
    wire [127:0] word;
    gemma_tensor_pack packer(
        .clk(clk),.reset(pack_reset),.scalar_valid(state==PACK_SCALARS),
        .scalar_ready(scalar_ready),.scalar_data(input_word[lane*32+:32]),
        .scalar_last(read_left==0 && lane==3),.block_valid(block_valid),
        .block_ready(block_ready && !block_error),.block_data(block),
        .block_last(block_last),.block_error(block_error));
    gemma_q8_to_dma pack_words(
        .clk(clk),.reset(pack_reset),.block_valid(block_valid && !block_error),
        .block_ready(block_ready),.block_data(block),.block_last(block_last),
        .word_valid(word_valid),.word_ready(word_ready),.word_data(word),.word_last(word_last));
    // CHOOSE prioritizes gearbox output. A buffered input read is never
    // started while the packer waits to emit its previous full block.
    assign word_ready=state==CHOOSE && pack_job && word_valid;
    wire [31:0] converted0,converted1;
    gemma_q40_to_float lo(.in_data(input_word[63:0]),.out_data(converted0));
    gemma_q40_to_float hi(.in_data(input_word[127:64]),.out_data(converted1));

    assign cmd_ready=resetn && state==IDLE;
    assign retire_valid=resetn && state==FINISH;
    assign mem_valid=resetn && (state==READ_REQ || state==WRITE_REQ);
    assign mem_write=state==WRITE_REQ;
    assign mem_addr=mem_write ? dst : src;
    assign mem_wdata=output_word;
    assign rsp_ready=resetn && (state==READ_ACK || state==WRITE_ACK);
    always @(posedge clk) begin
        if (!resetn) begin
            state<=IDLE; retire_fault<=0; retire_read_bytes<=0; retire_write_bytes<=0;
            retire_index<=0; retire_epoch<=0; retire_position<=0;
        end else case (state)
            IDLE: if (cmd_valid) begin
                retire_index<=cmd_index; retire_epoch<=cmd_epoch; retire_position<=cmd_position;
                retire_fault<=!descriptor_ok; retire_read_bytes<=0; retire_write_bytes<=0;
                src<=cmd_src0; dst<=cmd_dst; read_left<=read_size; write_left<=write_size;
                pack_job<=cmd_op==PACK; upper_pair<=0;
                state<=descriptor_ok ? INIT : FINISH;
            end
            INIT: state<=CHOOSE;
            CHOOSE: begin
                if (pack_job && block_valid && block_error) state<=FAIL;
                else if (pack_job && word_valid) begin
                    if (word_last!=(write_left==16)) state<=FAIL;
                    else begin output_word<=word; state<=WRITE_REQ; end
                end else if (read_left!=0 && (!pack_job || scalar_ready)) state<=READ_REQ;
            end
            READ_REQ: if (mem_ready) state<=READ_ACK;
            READ_ACK: if (rsp_valid) begin
                if (rsp_error) state<=FAIL;
                else begin
                    input_word<=rsp_data; lane<=0; src<=src+16; read_left<=read_left-16;
                    retire_read_bytes<=retire_read_bytes+16; state<=pack_job ? PACK_SCALARS : CONVERT_PAIR;
                end
            end
            PACK_SCALARS: if (scalar_ready) begin
                lane<=lane+1'b1;
                if (lane==3) state<=CHOOSE;
            end
            CONVERT_PAIR: begin
                if (upper_pair) output_word[127:64]<={converted1,converted0};
                else output_word[63:0]<={converted1,converted0};
                upper_pair<=!upper_pair; state<=upper_pair ? WRITE_REQ : CHOOSE;
            end
            WRITE_REQ: if (mem_ready) state<=WRITE_ACK;
            WRITE_ACK: if (rsp_valid) begin
                if (rsp_error) state<=FAIL;
                else begin
                    dst<=dst+16; write_left<=write_left-16; retire_write_bytes<=retire_write_bytes+16;
                    if (write_left==16) state<=read_left==0 ? FINISH : FAIL;
                    else state<=CHOOSE;
                end
            end
            FAIL: begin retire_fault<=1; state<=FINISH; end
            FINISH: if (retire_ready) state<=IDLE;
            default: state<=FAIL;
        endcase
    end
`ifdef FORMAL
    reg f_started=0;
    always @(posedge clk) begin
        if (!f_started) assume(!resetn);
        f_started<=1;
        if (f_started && resetn && $past(resetn)) begin
            assert(!(mem_valid && retire_valid));
            assert(!(mem_valid && rsp_ready));
            if ($past(mem_valid && !mem_ready)) begin
                assert(mem_valid && mem_addr==$past(mem_addr) && mem_write==$past(mem_write));
                if(mem_write) assert(mem_wdata==$past(mem_wdata));
            end
            if ($past(retire_valid && !retire_ready)) begin
                assert(retire_valid);
                assert({retire_index,retire_epoch,retire_position,retire_fault,
                        retire_read_bytes,retire_write_bytes}==
                       $past({retire_index,retire_epoch,retire_position,retire_fault,
                              retire_read_bytes,retire_write_bytes}));
            end
            if (mem_valid) assert(mem_addr[3:0]==0);
        end
    end
`endif
    // src1 is reserved in the common resident command descriptor.
    wire unused_src1=^cmd_src1;
endmodule
`default_nettype wire
