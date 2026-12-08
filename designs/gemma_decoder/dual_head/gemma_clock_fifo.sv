`default_nettype none
// Gray-pointer asynchronous FIFO, with a destination register holding VALID/data
// through backpressure. Only the owning domain changes its pointer and memory port.
module gemma_clock_fifo #(parameter WIDTH=1, ADDR_BITS=3)(
    input wire s_clk,s_resetn,s_valid, output wire s_ready, input wire [WIDTH-1:0] s_data,
    input wire m_clk,m_resetn,output reg m_valid,input wire m_ready,output reg [WIDTH-1:0] m_data);
    localparam PTR=ADDR_BITS+1;
    (* ram_style="distributed" *) reg [WIDTH-1:0] payload [0:(1<<ADDR_BITS)-1];
    reg [PTR-1:0] wr,rd;
    (* KEEP="TRUE", DONT_TOUCH="TRUE" *) reg [PTR-1:0] wr_gray,rd_gray;
    (* ASYNC_REG="TRUE", DONT_TOUCH="TRUE" *) reg [PTR-1:0] wr_meta,wr_sync,rd_meta,rd_sync;
    wire [PTR-1:0] wr_next=wr+1'b1, rd_next=rd+1'b1;
    assign s_ready=s_resetn && wr_gray!={~rd_sync[PTR-1:PTR-2],rd_sync[PTR-3:0]};
    always @(posedge s_clk) begin
        if (!s_resetn) begin wr<=0;wr_gray<=0;rd_meta<=0;rd_sync<=0; end
        else begin
            rd_meta<=rd_gray;rd_sync<=rd_meta;
            if (s_valid && s_ready) begin
                payload[wr[ADDR_BITS-1:0]]<=s_data;
                wr<=wr_next;wr_gray<=wr_next^(wr_next>>1);
            end
        end
    end
    always @(posedge m_clk) begin
        if (!m_resetn) begin rd<=0;rd_gray<=0;wr_meta<=0;wr_sync<=0;m_valid<=0; end
        else begin
            wr_meta<=wr_gray;wr_sync<=wr_meta;
            if (!m_valid || m_ready) begin
                m_valid<=rd_gray!=wr_sync;
                if (rd_gray!=wr_sync) begin
                    m_data<=payload[rd[ADDR_BITS-1:0]];
                    rd<=rd_next;rd_gray<=rd_next^(rd_next>>1);
                end
            end
        end
    end
endmodule
`default_nettype wire
