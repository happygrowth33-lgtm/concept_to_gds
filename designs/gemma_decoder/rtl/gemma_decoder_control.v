`timescale 1ns/1ps
`default_nettype none
module gemma_decoder_control #(
    parameter [31:0] OP_MASK=0,
    parameter [31:0] FALLBACK_MASK=0
) (
    input wire clk, resetn,
    input wire [15:0] s_axi_awaddr, input wire s_axi_awvalid, output wire s_axi_awready,
    input wire [31:0] s_axi_wdata, input wire [3:0] s_axi_wstrb,
    input wire s_axi_wvalid, output wire s_axi_wready,
    output reg [1:0] s_axi_bresp, output reg s_axi_bvalid, input wire s_axi_bready,
    input wire [15:0] s_axi_araddr, input wire s_axi_arvalid, output wire s_axi_arready,
    output reg [31:0] s_axi_rdata, output reg [1:0] s_axi_rresp,
    output reg s_axi_rvalid, input wire s_axi_rready,

    output reg begin_valid, input wire begin_ready,
    output reg [15:0] begin_epoch, output reg [223:0] begin_bases,
    output reg token_valid, input wire token_ready,
    output wire [15:0] token_epoch, output reg [15:0] token_position,
    output reg [31:0] token_id, output reg token_gather,token_pair,output reg [31:0] token_second_id,pair_scratch,input wire first_published,

    input wire result_valid, output wire result_ready,
    input wire result_is_begin, result_has_token,
    input wire [1:0] result_status,
    input wire [31:0] result_token_id, issued_commands, retired_commands, stale_completions,
    input wire [9:0] cmd_index,
    input wire all_endpoints_idle
);
    `include "deck.vh"
    localparam [1:0] OKAY=2'b00, SLVERR=2'b10;
    reg have_aw, have_w;
    reg [15:0] saved_addr;
    reg [31:0] saved_data;
    reg [3:0] saved_strb;
    wire aw_accept=s_axi_awvalid && s_axi_awready;
    wire w_accept=s_axi_wvalid && s_axi_wready;
    wire wr=(have_aw || aw_accept) && (have_w || w_accept);
    wire [15:0] wr_addr=have_aw ? saved_addr : s_axi_awaddr;
    wire [31:0] wr_data=have_w ? saved_data : s_axi_wdata;
    wire [3:0] wr_strb=have_w ? saved_strb : s_axi_wstrb;
    assign s_axi_awready=resetn && !s_axi_bvalid && !have_aw;
    assign s_axi_wready=resetn && !s_axi_bvalid && !have_w;
    assign s_axi_arready=resetn && !s_axi_rvalid;

    reg first_committed;
    reg active, published, is_begin, has_token;
    reg [1:0] status;
    reg [31:0] saved_token, cycles;
    wire busy=begin_valid || token_valid || active;
    wire quiescent=!busy && all_endpoints_idle && begin_ready;
    assign token_epoch=begin_epoch;
    assign result_ready=active;

    always @(posedge clk) begin
        if (!resetn) begin
            have_aw<=0; have_w<=0; s_axi_bvalid<=0; s_axi_bresp<=0;
            s_axi_rvalid<=0; s_axi_rresp<=0; s_axi_rdata<=0;
            begin_valid<=0; token_valid<=0;
            begin_epoch<=0; begin_bases<=0; token_position<=0; token_id<=0; token_gather<=0;
            first_committed<=0;token_pair<=0;token_second_id<=0;pair_scratch<=0;
            active<=0; published<=0; is_begin<=0; has_token<=0; status<=0; saved_token<=0; cycles<=0;
        end else begin
            if (s_axi_bvalid && s_axi_bready) s_axi_bvalid<=0;
            if (s_axi_rvalid && s_axi_rready) s_axi_rvalid<=0;
            if (aw_accept) begin have_aw<=1; saved_addr<=s_axi_awaddr; end
            if (w_accept) begin have_w<=1; saved_data<=s_axi_wdata; saved_strb<=s_axi_wstrb; end
            if(first_published) first_committed<=1;
            if (busy) cycles<=cycles+1'b1;
            if (begin_valid && begin_ready) begin begin_valid<=0; active<=1; end
            if (token_valid && token_ready) begin token_valid<=0; active<=1; end
            if (result_valid && result_ready) begin
                active<=0;
                published<=1;
                is_begin<=result_is_begin;
                has_token<=result_has_token;
                status<=result_status;
                saved_token<=result_token_id;
            end
            if (wr) begin
                have_aw<=0; have_w<=0;
                s_axi_bvalid<=1; s_axi_bresp<=SLVERR;
                if (!busy && wr_strb==4'hf) begin
                    case (wr_addr)
                        16'h0004: if (quiescent && (wr_data==1 || wr_data==2 || wr_data==3)) begin
                            begin_valid<=wr_data==1;
                            token_valid<=wr_data!=1;token_pair<=wr_data==3;first_committed<=0;
                            published<=0; is_begin<=0; has_token<=0;
                            status<=0; saved_token<=0; cycles<=0;
                            s_axi_bresp<=OKAY;
                        end
                        16'h0080: begin token_second_id<=wr_data;s_axi_bresp<=OKAY;end
                        16'h0084: begin pair_scratch<=wr_data;s_axi_bresp<=OKAY;end
                        16'h000c: if (wr_data[31:16]==0) begin begin_epoch<=wr_data[15:0]; s_axi_bresp<=OKAY; end
                        16'h0010: begin token_id<=wr_data; s_axi_bresp<=OKAY; end
                        16'h0014: if (wr_data[31:16]==0) begin token_position<=wr_data[15:0]; s_axi_bresp<=OKAY; end
                        16'h0018: if (wr_data<=1) begin token_gather<=wr_data[0]; s_axi_bresp<=OKAY; end
                        16'h0020: begin begin_bases[31:0]<=wr_data; s_axi_bresp<=OKAY; end
                        16'h0024: begin begin_bases[63:32]<=wr_data; s_axi_bresp<=OKAY; end
                        16'h0028: begin begin_bases[95:64]<=wr_data; s_axi_bresp<=OKAY; end
                        16'h002c: begin begin_bases[127:96]<=wr_data; s_axi_bresp<=OKAY; end
                        16'h0030: begin begin_bases[159:128]<=wr_data; s_axi_bresp<=OKAY; end
                        16'h0034: begin begin_bases[191:160]<=wr_data; s_axi_bresp<=OKAY; end
                        16'h0038: begin begin_bases[223:192]<=wr_data; s_axi_bresp<=OKAY; end
                        default: s_axi_bresp<=SLVERR;
                    endcase
                end
            end
            if (s_axi_arvalid && s_axi_arready) begin
                s_axi_rvalid<=1; s_axi_rresp<=OKAY;
                case (s_axi_araddr)
                    16'h0080: s_axi_rdata<=token_second_id;
                    16'h0084: s_axi_rdata<=pair_scratch;
                    16'h0088: s_axi_rdata<={30'd0,(token_pair && published && status==0),first_committed};
                    16'h0000: s_axi_rdata<=32'h47444501;
                    16'h0008: s_axi_rdata<={25'd0,status,is_begin,has_token,status!=0,published,busy};
                    16'h000c: s_axi_rdata<={16'd0,begin_epoch};
                    16'h0010: s_axi_rdata<=token_id;
                    16'h0014: s_axi_rdata<={16'd0,token_position};
                    16'h0018: s_axi_rdata<={31'd0,token_gather};
                    16'h0020: s_axi_rdata<=begin_bases[31:0];
                    16'h0024: s_axi_rdata<=begin_bases[63:32];
                    16'h0028: s_axi_rdata<=begin_bases[95:64];
                    16'h002c: s_axi_rdata<=begin_bases[127:96];
                    16'h0030: s_axi_rdata<=begin_bases[159:128];
                    16'h0034: s_axi_rdata<=begin_bases[191:160];
                    16'h0038: s_axi_rdata<=begin_bases[223:192];
                    16'h0040: s_axi_rdata<=saved_token;
                    16'h0044: s_axi_rdata<=issued_commands;
                    16'h0048: s_axi_rdata<=retired_commands;
                    16'h004c: s_axi_rdata<=stale_completions;
                    16'h0050: s_axi_rdata<=cycles;
                    16'h0054: s_axi_rdata<={22'd0,cmd_index};
                    16'h0058: s_axi_rdata<={16'd0,MAX_POSITION};
                    16'h005c: s_axi_rdata<=ARENA_4_BYTES;
                    16'h0060: s_axi_rdata<=ARENA_5_BYTES;
                    16'h0064: s_axi_rdata<=ARENA_6_BYTES;
                    16'h0068: s_axi_rdata<=PROFILE_ID;
                    16'h006c: s_axi_rdata<={22'd0,WARMUP_LAST};
                    16'h0070: s_axi_rdata<={22'd0,LAST_COMMAND};
                    16'h0074: s_axi_rdata<=OP_MASK;
                    16'h0078: s_axi_rdata<=FALLBACK_MASK;
                    16'h007c: s_axi_rdata<={30'd0,published,quiescent};
                    default: begin s_axi_rresp<=SLVERR; s_axi_rdata<=0; end
                endcase
            end
        end
    end
endmodule
`default_nettype wire
