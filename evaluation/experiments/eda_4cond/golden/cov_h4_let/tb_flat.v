`timescale 1ns/1ps
module RefModule (input clk, input we, input [2:0] addr,
                 input [7:0] wdata, output reg [7:0] rdata);
  reg [7:0] mem [0:7];
  always @(posedge clk)
    if (we) mem[addr] <= wdata;
  always @*
    rdata = mem[addr];
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg we = 0;
  reg [2:0] addr = 0;
  reg [7:0] wdata = 0;
  wire [7:0] rdata_ref, rdata_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .we(we), .addr(addr), .wdata(wdata), .rdata(rdata_ref));
  TopModule  d(.clk(clk), .we(we), .addr(addr), .wdata(wdata), .rdata(rdata_dut));
  initial begin
    for (n = 0; n < 8; n = n + 1) begin
      @(negedge clk);
      addr = n[2:0];
      wdata = (n + 1) * 8'h11;
      we = 1;
    end
    @(negedge clk);
    we = 0;
    for (n = 0; n < 8; n = n + 1) begin
      addr = n[2:0];
      #2;
      if (rdata_ref !== rdata_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
