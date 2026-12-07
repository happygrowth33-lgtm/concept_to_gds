module gemma_attention_endpoint_tb(
    input clk,resetn,cmd_valid,retire_ready,bram_grant,mem_ready,rsp_valid,rsp_error,
    input [7:0] cmd_op,cmd_head,cmd_layer, input [9:0] cmd_index,
    input [15:0] cmd_epoch,cmd_position,cmd_first_key,cmd_visible_keys,
    input [31:0] cmd_width,cmd_rows,cmd_src0,cmd_src1,cmd_dst,
    output cmd_ready,retire_valid,retire_fault,mem_valid,mem_write,rsp_ready,
    output [9:0] retire_index, output [15:0] retire_epoch,retire_position,
    output [31:0] retire_read_bytes,retire_write_bytes,mem_addr,
    output [127:0] mem_wdata, input [127:0] rsp_data,
    output [31:0] aw_first_count,w_first_count, output probe_bram_wait,probe_scalar,
    output [6:0] probe_fifo_fill
);
    wire reset=!resetn;
    wire reqv,reqr,reqw,rv,rr,re;
    wire [31:0] addr;
    wire [127:0] data,payload;
    wire m_axi_arvalid,m_axi_arready,m_axi_rvalid,m_axi_rready,m_axi_rlast;
    wire m_axi_awvalid,m_axi_awready,m_axi_wvalid,m_axi_wready,m_axi_wlast,m_axi_bvalid,m_axi_bready;
    wire [31:0] m_axi_araddr,m_axi_awaddr;
    wire [7:0] m_axi_arlen,m_axi_awlen;
    wire [2:0] m_axi_arsize,m_axi_awsize;
    wire [1:0] m_axi_arburst,m_axi_awburst,m_axi_rresp,m_axi_bresp;
    wire [15:0] m_axi_wstrb;
    wire [127:0] m_axi_wdata,m_axi_rdata;
    gemma_attention_endpoint endpoint(.mem_valid(reqv),.mem_ready(reqr),.mem_write(reqw),
        .mem_addr(addr),.mem_wdata(data),.rsp_valid(rv),.rsp_ready(rr),.rsp_error(re),.rsp_data(payload),.*);
    assign probe_bram_wait=!bram_grant && endpoint.queue.fill!=0 && !endpoint.queue.current_valid;
    assign probe_fifo_fill=endpoint.queue.fill;
    assign probe_scalar=endpoint.fifo_valid && endpoint.fifo_take;
    gemma_tensor_axi hp(.mem_valid(reqv),.mem_ready(reqr),.mem_write(reqw),
        .mem_addr(addr),.mem_wdata(data),.rsp_valid(rv),.rsp_ready(rr),.rsp_error(re),.rsp_data(payload),.*);
    // AXI slave represents the interconnect and routes transactions to the independent C++ memory model.
    reg [2:0] slave_phase;
    reg [7:0] cycle;
    reg aw_seen,w_seen,write_kind;
    reg [31:0] held_addr,aw_count,w_count;
    reg [127:0] held_data;
    assign aw_first_count=aw_count;
    assign w_first_count=w_count;
    assign m_axi_arready=!reset && slave_phase==0 && cycle[1:0]!=0;
    assign m_axi_awready=!reset && slave_phase==0 && !aw_seen && cycle[2];
    assign m_axi_wready=!reset && slave_phase==0 && !w_seen && !cycle[2];
    assign mem_valid=!reset && slave_phase==1;
    assign mem_addr=held_addr;
    assign mem_write=write_kind;
    assign mem_wdata=held_data;
    assign m_axi_bvalid=slave_phase==2 && write_kind && rsp_valid;
    assign m_axi_rvalid=slave_phase==2 && !write_kind && rsp_valid;
    assign m_axi_rresp=rsp_error ? 2'b10 : 0;
    assign m_axi_bresp=m_axi_rresp;
    assign m_axi_rlast=1;
    assign m_axi_rdata=rsp_data;
    assign rsp_ready=slave_phase==2 && (write_kind ? m_axi_bready : m_axi_rready);
    always @(posedge clk) begin
        if(reset) begin slave_phase<=0; aw_seen<=0; w_seen<=0; cycle<=0; aw_count<=0; w_count<=0; end
        else begin
            cycle<=cycle+1'b1;
            if(slave_phase==0) begin
                if(m_axi_arvalid && m_axi_arready) begin
                    if(m_axi_arlen || m_axi_arsize!=4 || m_axi_arburst!=1) $fatal;
                    held_addr<=m_axi_araddr; write_kind<=0; slave_phase<=1;
                end
                if(m_axi_awvalid && m_axi_awready) begin
                    if(m_axi_awlen || m_axi_awsize!=4 || m_axi_awburst!=1) $fatal;
                    held_addr<=m_axi_awaddr; aw_seen<=1; if(!w_seen) aw_count<=aw_count+1;
                end
                if(m_axi_wvalid && m_axi_wready) begin
                    if(m_axi_wstrb!=16'hffff || !m_axi_wlast) $fatal;
                    held_data<=m_axi_wdata; w_seen<=1; if(!aw_seen) w_count<=w_count+1;
                end
                if(aw_seen && w_seen) begin slave_phase<=1; write_kind<=1; end
            end else if(slave_phase==1 && mem_ready) slave_phase<=2;
            else if(slave_phase==2 && rsp_valid && rsp_ready) begin
                aw_seen<=0; w_seen<=0; slave_phase<=0;
            end
        end
    end
endmodule
