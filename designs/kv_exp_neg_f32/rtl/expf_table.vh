function [63:0] table_entry(input [4:0] index);
    case(index)
        5'd0: table_entry = 64'h3ff0000000000000;
        5'd1: table_entry = 64'h3fefd9b0d3158574;
        5'd2: table_entry = 64'h3fefb5586cf9890f;
        5'd3: table_entry = 64'h3fef9301d0125b51;
        5'd4: table_entry = 64'h3fef72b83c7d517b;
        5'd5: table_entry = 64'h3fef54873168b9aa;
        5'd6: table_entry = 64'h3fef387a6e756238;
        5'd7: table_entry = 64'h3fef1e9df51fdee1;
        5'd8: table_entry = 64'h3fef06fe0a31b715;
        5'd9: table_entry = 64'h3feef1a7373aa9cb;
        5'd10: table_entry = 64'h3feedea64c123422;
        5'd11: table_entry = 64'h3feece086061892d;
        5'd12: table_entry = 64'h3feebfdad5362a27;
        5'd13: table_entry = 64'h3feeb42b569d4f82;
        5'd14: table_entry = 64'h3feeab07dd485429;
        5'd15: table_entry = 64'h3feea47eb03a5585;
        5'd16: table_entry = 64'h3feea09e667f3bcd;
        5'd17: table_entry = 64'h3fee9f75e8ec5f74;
        5'd18: table_entry = 64'h3feea11473eb0187;
        5'd19: table_entry = 64'h3feea589994cce13;
        5'd20: table_entry = 64'h3feeace5422aa0db;
        5'd21: table_entry = 64'h3feeb737b0cdc5e5;
        5'd22: table_entry = 64'h3feec49182a3f090;
        5'd23: table_entry = 64'h3feed503b23e255d;
        5'd24: table_entry = 64'h3feee89f995ad3ad;
        5'd25: table_entry = 64'h3feeff76f2fb5e47;
        5'd26: table_entry = 64'h3fef199bdd85529c;
        5'd27: table_entry = 64'h3fef3720dcef9069;
        5'd28: table_entry = 64'h3fef5818dcfba487;
        5'd29: table_entry = 64'h3fef7c97337b9b5f;
        5'd30: table_entry = 64'h3fefa4afa2a490da;
        5'd31: table_entry = 64'h3fefd0765b6e4540;
    endcase
endfunction
