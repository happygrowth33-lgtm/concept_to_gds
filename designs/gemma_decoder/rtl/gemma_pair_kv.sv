// Interpose only on the native single-transaction local tensor interface.
module gemma_pair_kv(
    input wire clk,resetn,clear,pair_active,context_one,
    input wire [7:0] op,layer,input wire [15:0] first_position,input wire [31:0] kv_base,
    input wire commit,commit_one,output reg commit_done,commit_fault,
    input wire req,wr,input wire [31:0] addr,input wire [127:0] wdata,
    output wire ready,valid,error,output wire [127:0] rdata,input wire accept,
    output wire mem_valid,mem_write,output wire [31:0] mem_addr,output wire [127:0] mem_wdata,
    input wire mem_ready,rsp_valid,rsp_error,input wire [127:0] rsp_data,output wire rsp_ready
);
    `include "tensor_layout.svh"
    localparam IDLE=0,FETCH=1,SEND=2,WAIT_B=3;
    reg [1:0] state;
    reg pending,local_error;
    reg [127:0] local_data,copy_data;
    reg [17:0] complete[0:1];
    reg [5:0] next_beat[0:1];
    reg [4:0] copy_layer;
    reg [5:0] copy_beat;
    reg copy_context;
    wire [4:0] which=state==IDLE ? layer[4:0] : copy_layer;
    wire ring=which!=5 && which!=11 && which!=17;
    wire [31:0] layer_base=kv_base+({15'd0,layer_rows_offset(which)}<<10);
    wire [31:0] row0=layer_base+row_offset(first_position[14:0],ring);
    wire [31:0] row1=layer_base+row_offset(first_position[14:0]+15'd1,ring);
    wire hit0=addr>=row0 && (addr-row0)<1024;
    wire hit1=addr>=row1 && (addr-row1)<1024;
    wire stage_write=pair_active && op==10 && wr;
    wire stage_read=pair_active && op==11 && !wr &&
        ((hit0 && complete[0][which]) || (context_one && hit1 && complete[1][which]));
    wire intercept=stage_write || stage_read;
    wire owner=stage_write ? context_one : hit1;
    wire [31:0] offset=addr-(owner ? row1 : row0);
    wire [5:0] beat=offset[9:4];
    wire bad_write=which>=18 || !(owner ? hit1 : hit0) || |offset[3:0] ||
        beat!=next_beat[owner] || complete[owner][which];
    // One RAM per context; 18 contiguous rows of 64 beats.
    (* ram_style="block" *) reg [127:0] shadow[0:2303];
    wire [11:0] at=(owner ? 12'd1152 : 12'd0)+{which,6'b0}+beat;
    wire [11:0] copy_at=(copy_context ? 12'd1152 : 12'd0)+{copy_layer,6'b0}+copy_beat;
    assign ready=state==IDLE && !commit && !pending && mem_ready;
    assign valid=pending || (state==IDLE && rsp_valid);
    assign error=pending ? local_error : rsp_error;
    assign rdata=pending ? local_data : rsp_data;
    assign mem_valid=state==SEND || (state==IDLE && !commit && !pending && !intercept && req);
    assign mem_write=state==SEND || wr;
    assign mem_addr=state==SEND ? (copy_context ? row1 : row0)+{22'b0,copy_beat,4'b0} : addr;
    assign mem_wdata=state==SEND ? copy_data : wdata;
    assign rsp_ready=state==WAIT_B || (state==IDLE && !pending && accept);
    always @(posedge clk) begin
        if(!resetn || clear) begin
            state<=IDLE;pending<=0;complete[0]<=0;complete[1]<=0;
            next_beat[0]<=0;next_beat[1]<=0;commit_done<=0;commit_fault<=0;
        end else begin
            commit_done<=0;
            if(pending && accept) pending<=0;
            case(state)
                IDLE: if(commit && !commit_done) begin
                    copy_context<=commit_one;copy_layer<=0;copy_beat<=0;
                    if(!(&complete[commit_one])) begin commit_fault<=1;commit_done<=1;end
                    else begin commit_fault<=0;state<=FETCH;end
                end else if(req && ready && intercept) begin
                    pending<=1;local_error<=stage_write && bad_write;
                    if(stage_write && !bad_write) begin
                        shadow[at]<=wdata;next_beat[owner]<=beat+1'b1;
                        if(beat==63) complete[owner][which]<=1;
                    end else if(stage_read) local_data<=shadow[at];
                end
                FETCH: begin copy_data<=shadow[copy_at];state<=SEND;end
                SEND: if(mem_ready) state<=WAIT_B;
                WAIT_B: if(rsp_valid) begin
                    if(rsp_error || (copy_layer==17 && copy_beat==63)) begin
                        commit_done<=1;commit_fault<=rsp_error;state<=IDLE;
                    end else begin
                        copy_beat<=copy_beat+1'b1;
                        if(copy_beat==63) copy_layer<=copy_layer+1'b1;
                        state<=FETCH;
                    end
                end
            endcase
        end
    end
endmodule
