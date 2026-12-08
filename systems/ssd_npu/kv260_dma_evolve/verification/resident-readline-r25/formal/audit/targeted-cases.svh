        // A fault on a demanded singleton must reach its reply.
        read_cmd('hf10,1,0,0,-1);
        // Replacing a full victim then receiving a short frame must leave its new tag invalid.
        flush;
        read_cmd('h1200,1,-1,0,-1);
        read_cmd('h1300,1,-1,0,-1);
        read_cmd('h1530,1,-1,8,-1);
        read_cmd('h1530,1,-1,0,-1);
        // Flushing in the same cycle a cached address is accepted forbids a hit.
        memory['h1530/16] = 128'h9988776655443322;
        line_flush=1;
        start('h1530,0,0); line_flush=0; #1;
        if (!m_axi_arvalid || m_axi_araddr!='h1530 || m_axi_arlen!=0)
            $fatal(1,"flush coinciding with cached request must issue an exact singleton AR");
        m_axi_arready=1; tick; m_axi_arready=0;
        m_axi_rvalid=1; m_axi_rlast=1; m_axi_rdata=memory['h1530/16]; m_axi_rresp=0; tick; m_axi_rvalid=0;
        reply(0,memory['h1530/16]);
        flush;
