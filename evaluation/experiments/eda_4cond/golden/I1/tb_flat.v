`timescale 1ns/1ps
module RefModule (input clk, input rst,
                 output reg [7:0] data, output reg valid);
  always @(posedge clk)
    if (rst) data <= 8'd0;
    else data <= data + 8'd1;
  always @*
    valid = (data != 8'hFF);
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1;
  wire [7:0] data_ref, data_dut;
  wire valid_ref, valid_dut;
  integer err = 0, n = 0;

  RefModule g(.clk(clk), .rst(rst), .data(data_ref), .valid(valid_ref));
  TopModule  d(.clk(clk), .rst(rst), .data(data_dut), .valid(valid_dut));

  initial begin
    repeat (3) @(posedge clk);   // rst high: both settle to 0
    rst = 0;
    repeat (300) begin
      @(posedge clk);
      if ((n % 17) == 5) rst = 1;
      if ((n % 23) == 11) rst = 0;
      @(negedge clk);
      n = n + 1;
      if (data_ref !== data_dut) err = err + 1;
      if (valid_ref !== valid_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
