interface regfile_if(input logic clk);
    logic we;
    logic [2:0] addr;
    logic [7:0] wdata;
    logic [7:0] rdata;
    modport dut(input clk, input we, input addr, input wdata, output rdata);
endinterface

module TopModule (regfile_if.dut r);
    logic [7:0] mem [0:7];
    always_ff @(posedge r.clk)
        if (r.we) mem[r.addr] <= r.wdata;
    always_comb r.rdata = mem[r.addr];
endmodule
