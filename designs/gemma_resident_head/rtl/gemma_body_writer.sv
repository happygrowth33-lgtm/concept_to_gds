// Four FP32 scores form one AXI beat; retain full results until input passes validation.
module gemma_body_writer #(parameter integer PORTS=4)(
    input wire clk,resetn,capture,start,input wire [31:0] dest,
    input wire [11:0] rows,shard_rows,
    input wire [3:0] score_valid,input wire [67:0] local_row,input wire [127:0] score_data,
    output reg done,error,output reg [31:0] bytes,
    output reg [31:0] awaddr,output reg [7:0] awlen,output reg awvalid,input wire awready,
    output reg [127:0] wdata,output reg wlast,wvalid,input wire wready,
    output wire bready,input wire bvalid,input wire [1:0] bresp
);
    localparam DEPTH=512/PORTS, AW=$clog2(DEPTH);
    localparam IDLE=0,PREP=1,FETCH=2,LOAD=3,SEND=4,RESP=5;
    reg [2:0] state;
    reg [9:0] beats_left;
    reg [4:0] burst_left;
    reg [31:0] next_addr;
    reg [1:0] bank;
    reg [AW-1:0] offset;
    wire [127:0] rd[0:PORTS-1];
    genvar p;
    for(p=0;p<PORTS;p=p+1) begin: buffers
        reg [95:0] partial;
        (* ram_style="block" *) reg [127:0] ram[0:DEPTH-1];
        reg [127:0] q;
        wire [16:0] row=local_row[p*17+:17];
        wire [31:0] score=score_data[p*32+:32];
        always @(posedge clk) begin
            if(capture && score_valid[p]) begin
                case(row[1:0])
                    0: partial[31:0]<=score;
                    1: partial[63:32]<=score;
                    2: partial[95:64]<=score;
                    3: ram[row[AW+1:2]]<={score,partial};
                endcase
            end
            if(state==FETCH) q<=ram[offset];
        end
        assign rd[p]=q;
    end
    wire [8:0] to_boundary=9'd256-{1'b0,next_addr[11:4]};
    wire [4:0] limit=to_boundary<16 ? to_boundary[4:0] : 5'd16;
    wire [4:0] burst=beats_left<limit ? beats_left[4:0] : limit;
    assign bready=resetn && state==RESP;
    always @(posedge clk) begin
        if(!resetn) begin
            state<=IDLE;awvalid<=0;wvalid<=0;done<=0;error<=0;bytes<=0;
            next_addr<=0;awaddr<=0;awlen<=0;wdata<=0;wlast<=0;bank<=0;offset<=0;beats_left<=0;burst_left<=0;
        end else begin
            done<=0;
            if(awvalid && awready) awvalid<=0;
            if(wvalid && wready) begin wvalid<=0;bytes<=bytes+16;end
            case(state)
                IDLE: if(start) begin
                    state<=PREP;bytes<=0;error<=0;next_addr<=dest;bank<=0;offset<=0;beats_left<=rows[11:2];
                end
                PREP: begin
                    awvalid<=1;awaddr<=next_addr;awlen<=burst-1'b1;burst_left<=burst;
                    next_addr<=next_addr+{burst,4'b0};state<=FETCH;
                end
                FETCH: state<=LOAD;
                LOAD: begin
                    wvalid<=1;wlast<=burst_left==1;wdata<=rd[PORTS==1 ? 0 : bank];
                    state<=SEND;
                end
                SEND: begin
                    if(wvalid && wready) begin
                        beats_left<=beats_left-1'b1;
                        if({1'b0,offset}+1'b1==shard_rows[11:2]) begin offset<=0;bank<=bank+1'b1;end
                        else offset<=offset+1'b1;
                        if(burst_left>1) begin burst_left<=burst_left-1'b1;state<=FETCH;end
                    end
                    if((!wvalid || wready) && wlast && (!awvalid || awready)) state<=RESP;
                end
                RESP: if(bvalid) begin
                    if(bresp!=0 || beats_left==0) begin error<=bresp!=0;done<=1;state<=IDLE;end
                    else state<=PREP;
                end
                default:state<=IDLE;
            endcase
        end
    end
endmodule
