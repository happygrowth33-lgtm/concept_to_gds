`timescale 1ns/1ps
`default_nettype none
// Issue checked resident projection commands to an exclusively owned PFL CSR.
module gemma_pfl_endpoint (
    input wire clk, resetn,
    input wire cmd_valid, output wire cmd_ready,
    input wire [7:0] cmd_op,
    input wire [9:0] cmd_index,
    input wire [15:0] cmd_epoch, cmd_position,
    input wire [31:0] cmd_width, cmd_rows, cmd_src0, cmd_src1, cmd_dst,
    input wire [31:0] cmd_read_bytes, cmd_write_bytes,
    output wire retire_valid, input wire retire_ready,
    output reg retire_fault,
    output reg [9:0] retire_index,
    output reg [15:0] retire_epoch, retire_position,
    output reg [31:0] retire_read_bytes, retire_write_bytes,

    output reg [18:0] cfg_awaddr, output wire cfg_awvalid, input wire cfg_awready,
    output reg [31:0] cfg_wdata, output wire [3:0] cfg_wstrb,
    output wire cfg_wvalid, input wire cfg_wready,
    input wire [1:0] cfg_bresp, input wire cfg_bvalid, output wire cfg_bready,
    output reg [18:0] cfg_araddr, output wire cfg_arvalid, input wire cfg_arready,
    input wire [31:0] cfg_rdata, input wire [1:0] cfg_rresp,
    input wire cfg_rvalid, output wire cfg_rready
);
    localparam [7:0] LEGACY_LINEAR=6, FUSED_FFN=13, EXACT_LINEAR=16, EXACT_FFN=17;
    localparam [2:0] IDLE=0, READ=1, READ_REPLY=2, WRITE=3, WRITE_REPLY=4, COMPLETE=5;
    reg [2:0] state;
    reg [3:0] read_step, write_step;
    reg sent_aw, sent_w;
    reg [7:0] op;
    reg [31:0] src0, src1, dest, rows, input_bytes, output_bytes;
    reg [6:0] blocks;
    reg [31:0] activation_beats;
    wire [31:0] launch_stride={25'd0,cmd_width[11:5]} * 32'd34;
    wire [31:0] weight_beats=(input_bytes >> 4) - activation_beats;

    assign cmd_ready=resetn && state==IDLE;
    assign retire_valid=resetn && state==COMPLETE;
    assign cfg_awvalid=resetn && state==WRITE && !sent_aw;
    assign cfg_wvalid=resetn && state==WRITE && !sent_w;
    assign cfg_wstrb=4'hf;
    assign cfg_bready=resetn && state==WRITE_REPLY;
    assign cfg_arvalid=resetn && state==READ;
    assign cfg_rready=resetn && state==READ_REPLY;

    always @* begin
        case (write_step)
            0: begin cfg_awaddr='h0c; cfg_wdata=src0; end
            1: begin cfg_awaddr='h10; cfg_wdata=input_bytes; end
            2: begin cfg_awaddr='h14; cfg_wdata=rows; end
            3: begin cfg_awaddr='h18; cfg_wdata=1; end
            4: begin cfg_awaddr='h3c; cfg_wdata=dest; end
            5: begin cfg_awaddr='h40; cfg_wdata=output_bytes; end
            6: begin cfg_awaddr='h54; cfg_wdata={25'd0,blocks}; end
            7: begin cfg_awaddr='h5c; cfg_wdata=op==FUSED_FFN ? 1 : op==EXACT_LINEAR ? 2 : op==EXACT_FFN ? 3 : 0; end
            8: begin cfg_awaddr='h64; cfg_wdata=src1; end
            9: begin cfg_awaddr='h68; cfg_wdata=1; end
            default: begin cfg_awaddr='h04; cfg_wdata=3; end
        endcase
        case (read_step)
            0: cfg_araddr='h50;
            1: cfg_araddr='h60;
            2: cfg_araddr=op==FUSED_FFN ? 19'h58 : op==EXACT_FFN ? 19'h80 : 19'h70;
            3,4: cfg_araddr='h08;
            5: cfg_araddr='h20;
            6: cfg_araddr='h24;
            7: cfg_araddr='h28;
            8: cfg_araddr='h30;
            9: cfg_araddr='h34;
            10: cfg_araddr='h44;
            11: cfg_araddr='h48;
            default: cfg_araddr='h4c;
        endcase
    end

    always @(posedge clk) begin
        if (!resetn) begin
            state<=IDLE; sent_aw<=0; sent_w<=0;
            read_step<=0; write_step<=0;
            retire_index<=0; retire_epoch<=0; retire_position<=0;
            retire_fault<=0; retire_read_bytes<=0; retire_write_bytes<=0;
        end else begin
            case (state)
                IDLE: if (cmd_valid) begin
                    op<=cmd_op; rows<=cmd_rows; blocks<=cmd_width[11:5];
                    src0<=cmd_src0; src1<=cmd_src1; dest<=cmd_dst;
                    input_bytes<=cmd_read_bytes; output_bytes<=cmd_write_bytes;
                    activation_beats<=(launch_stride+15)>>4;
                    retire_index<=cmd_index; retire_epoch<=cmd_epoch; retire_position<=cmd_position;
                    retire_fault<=0; retire_read_bytes<=0; retire_write_bytes<=0;
                    read_step<=0; write_step<=0; sent_aw<=0; sent_w<=0;
                    if ((cmd_op!=LEGACY_LINEAR && cmd_op!=FUSED_FFN && cmd_op!=EXACT_LINEAR && cmd_op!=EXACT_FFN) ||
                        (cmd_width!=640 && cmd_width!=1024 && cmd_width!=2048) ||
                        cmd_rows==0 || cmd_rows>4096 || cmd_read_bytes[3:0]!=0 ||
                        cmd_src0[3:0]!=0 || cmd_src1[3:0]!=0 || cmd_dst[3:0]!=0) begin
                        retire_fault<=1;
                        state<=COMPLETE;
                    end else state<=READ;
                end
                READ: if (cfg_arready) state<=READ_REPLY;
                READ_REPLY: if (cfg_rvalid) begin
                    if (cfg_rresp!=0) begin
                        retire_fault<=1;
                        // Once started, a failed MMIO poll alone cannot quiesce DMA.
                        state<=read_step==4 ? READ : COMPLETE;
                    end else begin
                        case (read_step)
                            0: if (cfg_rdata!=32'h50524701) begin retire_fault<=1; state<=COMPLETE; end
                               else begin read_step<=1; state<=READ; end
                            1: if (cfg_rdata!=32'h53504e01) begin retire_fault<=1; state<=COMPLETE; end
                               else begin read_step<=op==LEGACY_LINEAR ? 3 : 2; state<=READ; end
                            2: if (cfg_rdata!=(op==FUSED_FFN ? 32'h46555301 : op==EXACT_FFN ? 32'h46455801 : 32'h45585001)) begin
                                   retire_fault<=1; state<=COMPLETE;
                               end else begin read_step<=3; state<=READ; end
                            3: if (!cfg_rdata[0]) state<=WRITE;
                               else state<=READ;
                            4: if (!cfg_rdata[0] && cfg_rdata[1]) begin
                                   retire_fault<=retire_fault || cfg_rdata[2];
                                   read_step<=5; state<=READ;
                               end else state<=READ;
                            default: begin
                                case (read_step)
                                    5: begin retire_read_bytes<=cfg_rdata; if (cfg_rdata!=input_bytes) retire_fault<=1; end
                                    6,7: if (cfg_rdata!=rows) retire_fault<=1;
                                    8: if (cfg_rdata!=activation_beats) retire_fault<=1;
                                    9: if (cfg_rdata!=weight_beats) retire_fault<=1;
                                    10: begin retire_write_bytes<=cfg_rdata; if (cfg_rdata!=output_bytes) retire_fault<=1; end
                                    11: if (cfg_rdata==0) retire_fault<=1;
                                    default: if (cfg_rdata!=0) retire_fault<=1;
                                endcase
                                read_step<=read_step+1'b1;
                                state<=read_step==12 ? COMPLETE : READ;
                            end
                        endcase
                    end
                end
                WRITE: begin
                    if (cfg_awready) sent_aw<=1;
                    if (cfg_wready) sent_w<=1;
                    if ((sent_aw || cfg_awready) && (sent_w || cfg_wready)) state<=WRITE_REPLY;
                end
                WRITE_REPLY: if (cfg_bvalid) begin
                    sent_aw<=0; sent_w<=0;
                    if (cfg_bresp!=0) begin retire_fault<=1; state<=COMPLETE; end
                    else if (write_step==10) begin read_step<=4; state<=READ; end
                    else begin write_step<=write_step+1'b1; state<=WRITE; end
                end
                COMPLETE: if (retire_ready) state<=IDLE;
                default: state<=IDLE;
            endcase
        end
    end
endmodule
`default_nettype wire
