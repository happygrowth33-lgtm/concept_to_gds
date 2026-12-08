`default_nettype none
module gemma_tensor_move(
    input wire clk, reset,
    input wire cmd_valid, output wire cmd_ready,
    input wire [7:0] cmd_op, input wire [15:0] cmd_tag, cmd_epoch,
    input wire [4:0] cmd_layer, input wire [31:0] cmd_src, cmd_index, cmd_rows,
    output wire done_valid, input wire done_ready, output reg done_error,
    output reg [15:0] done_tag, output reg [31:0] done_bytes,
    output wire mem_valid, input wire mem_ready, output wire mem_write,
    output wire [31:0] mem_addr, output reg [127:0] mem_wdata,
    input wire rsp_valid, output wire rsp_ready, input wire rsp_error, input wire [127:0] rsp_data,
    input wire pair_valid, output wire pair_ready, input wire [31:0] pair_k, pair_v,
    output wire out_valid, input wire out_ready, output wire [31:0] out_data,
    output wire out_last, output reg [14:0] out_position,
    input wire pair_rewind,input wire [15:0] rewind_position,rewind_epoch,input wire [31:0] rewind_base
);
    `include "ffn_numeric.svh"
    localparam START=0, EMBED=1, GATHER=2, APPEND=3, REPLAY=4;
    localparam IDLE=0, READ_REQ=1, READ_WAIT=2, PARSE=3, COLLECT=4,
               WRITE_REQ=5, WRITE_WAIT=6, FINISH=7;
    localparam [31:0] CACHE_BYTES=108527616, HEAD_BYTES=178257920;
    reg [2:0] state, op;
    reg [31:0] cursor, cache_base, layer_base;
    reg [15:0] epoch;
    reg cache_valid, local_ring;
    reg [4:0] layer;
    reg [15:0] lengths [0:17];
    reg [14:0] position;
    reg [9:0] index;
    reg [5:0] block_byte;
    reg [15:0] scale;
    reg [127:0] beat;

    `include "tensor_layout.svh"
    function automatic [31:0] dequant(input [15:0] s, input [7:0] code);
        reg [7:0] mag, exponent;
        reg [18:0] value;
        reg [23:0] normalized;
        integer msb, bitno;
        begin
            mag=code[7] ? -code : code;
            value={s[14:10]!=0,s[9:0]}*mag;
            msb=0;
            for (bitno=1; bitno<19; bitno=bitno+1)
                if(value[bitno]) msb=bitno;
            // Half normal value is mantissa * 2^(e-25), subnormal 2^-24.
            exponent=102+(s[14:10]==0 ? 1 : s[14:10])+msb;
            normalized={5'd0,value}<<(23-msb);
            dequant={s[15]^code[7],value==0 ? 31'b0 : {exponent,normalized[22:0]}};
        end
    endfunction
    wire cmd_ring=cmd_layer!=5 && cmd_layer!=11 && cmd_layer!=17;
    wire [31:0] cmd_layer_base=cache_base+({15'd0,layer_rows_offset(cmd_layer)}<<10);
    wire [14:0] cmd_first=cmd_ring && cmd_index>=512 ? cmd_index[14:0]-15'd511 : 0;
    wire [47:0] gather_end={16'd0,cmd_src}+({16'd0,cmd_rows}*48'd2560);
    wire [7:0] current_byte=beat[8*cursor[3:0]+:8];
    wire [2:0] byte_step=op==EMBED ? (block_byte==0 ? 2 : 1) : 4;
    wire [4:0] next_offset={1'b0,cursor[3:0]}+byte_step;
    wire [4:0] safe_layer=cmd_layer<18 ? cmd_layer : 0;
    wire [15:0] saved_length=lengths[safe_layer];
    wire [15:0] oldest_live=cmd_ring && saved_length>512 ? saved_length-16'd512 : 0;
    wire prefix_live=cmd_index<saved_length && {1'b0,cmd_first}>=oldest_live;
    assign cmd_ready=!reset && state==IDLE;
    assign done_valid=!reset && state==FINISH;
    assign mem_valid=!reset && (state==READ_REQ || state==WRITE_REQ);
    assign mem_write=state==WRITE_REQ;
    assign mem_addr={cursor[31:4],4'b0};
    assign rsp_ready=!reset && (state==READ_WAIT || state==WRITE_WAIT);
    assign pair_ready=!reset && state==COLLECT;
    assign out_valid=!reset && state==PARSE && !(op==EMBED && block_byte==0);
    assign out_data=op==EMBED ? dequant(scale,current_byte) : beat[32*cursor[3:2]+:32];
    assign out_last=op==REPLAY ? index==255 && out_position==position : index==639;
    integer i;
    always @(posedge clk) begin
        if(reset) begin
            state<=IDLE; cache_valid<=0;
            for(i=0;i<18;i=i+1) lengths[i]<=0;
        end else if(pair_rewind) begin
            // The public prefix is still intact. Discard the speculative append cursors
            // before the scheduler replays position zero of the failed pair.
            state<=IDLE;cache_valid<=1;cache_base<=rewind_base;epoch<=rewind_epoch;
            for(i=0;i<18;i=i+1) lengths[i]<=rewind_position;
        end else case(state)
            IDLE: if(cmd_valid) begin
                done_tag<=cmd_tag; done_error<=0; done_bytes<=0;
                index<=0; block_byte<=0; out_position<=0;
                position<=cmd_index[14:0]; op<=cmd_op[2:0]; layer<=safe_layer;
                state<=FINISH;
                case(cmd_op)
                    START: if(cmd_src[3:0]!=0 || cmd_src>32'hffffffff-(CACHE_BYTES-1))
                        done_error<=1;
                    else begin
                        cache_valid<=1; epoch<=cmd_epoch; cache_base<=cmd_src;
                        for(i=0;i<18;i=i+1) lengths[i]<=0;
                    end
                    EMBED: if(cmd_src[3:0]!=0 || cmd_index>=262144 ||
                               cmd_src>32'hffffffff-(HEAD_BYTES-1)) done_error<=1;
                    else begin cursor<=cmd_src+cmd_index*680; state<=READ_REQ; end
                    GATHER: if(cmd_src[3:0]!=0 || cmd_index>=cmd_rows ||
                               gather_end>48'h100000000) done_error<=1;
                    else begin cursor<=cmd_src+cmd_index*2560; state<=READ_REQ; end
                    APPEND,REPLAY: if(!cache_valid || cmd_epoch!=epoch ||
                                      cmd_layer>=18 || cmd_index>=32768) done_error<=1;
                    else if(cmd_op==APPEND && cmd_index==lengths[safe_layer]) begin
                        cursor<=cmd_layer_base+row_offset(cmd_index[14:0],cmd_ring);
                        state<=COLLECT;
                    end else if(cmd_op==REPLAY && prefix_live) begin
                        local_ring<=cmd_ring; layer_base<=cmd_layer_base; out_position<=cmd_first;
                        cursor<=cmd_layer_base+row_offset(cmd_first,cmd_ring); state<=READ_REQ;
                    end else done_error<=1;
                    default: done_error<=1;
                endcase
            end
            READ_REQ: if(mem_ready) state<=READ_WAIT;
            READ_WAIT: if(rsp_valid) begin
                if(rsp_error) begin done_error<=1; state<=FINISH; end
                else begin beat<=rsp_data; done_bytes<=done_bytes+16; state<=PARSE; end
            end
            PARSE: if((op==EMBED && block_byte==0) || out_ready) begin
                cursor<=cursor+byte_step;
                if(next_offset[4]) state<=READ_REQ;
                if(op==EMBED && block_byte==0) begin
                    scale<=beat[16*cursor[3:1]+:16]; block_byte<=2;
                end else begin
                    index<=index+1'b1;
                    if(op==EMBED) block_byte<=block_byte==33 ? 0 : block_byte+1'b1;
                    if(out_last) state<=FINISH;
                    else if(op==REPLAY && index==255) begin
                        index<=0; out_position<=out_position+1'b1;
                        cursor<=layer_base+row_offset(out_position+1'b1,local_ring); state<=READ_REQ;
                    end
                end
            end
            COLLECT: if(pair_valid) begin
                mem_wdata[32*index[1:0]+:32]<={fp_half(pair_v),fp_half(pair_k)};
                index<=index+1'b1;
                if(index[1:0]==3) state<=WRITE_REQ;
            end
            WRITE_REQ: if(mem_ready) state<=WRITE_WAIT;
            WRITE_WAIT: if(rsp_valid) begin
                if(rsp_error) begin cache_valid<=0; done_error<=1; state<=FINISH; end
                else begin
                    done_bytes<=done_bytes+16;
                    if(index==256) begin lengths[layer]<=lengths[layer]+1'b1; state<=FINISH; end
                    else begin cursor<=cursor+16; state<=COLLECT; end
                end
            end
            FINISH: if(done_ready) state<=IDLE;
            default: begin state<=FINISH; cache_valid<=0; done_error<=1; end
        endcase
    end
    `ifdef FORMAL
    `include "lifetime.svh"
    `endif
endmodule
`default_nettype wire
