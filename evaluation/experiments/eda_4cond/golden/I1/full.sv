interface counter_if(input logic clk);
    logic rst;
    logic [7:0] data;
    logic valid;
    modport dut(input clk, input rst, output data, output valid);
endinterface

module TopModule (counter_if.dut b);
    always_ff @(posedge b.clk)
        if (b.rst) b.data <= 8'd0;
        else b.data <= b.data + 8'd1;
    always_comb b.valid = (b.data != 8'hFF);
endmodule
