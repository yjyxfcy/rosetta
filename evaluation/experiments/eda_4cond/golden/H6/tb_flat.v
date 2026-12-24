`timescale 1ns/1ps
module RefModule (input clk, input rst, input valid_i, input ready_i,
                 input [7:0] data_i, output reg ready_o, output reg valid_o,
                 output reg [7:0] data_o);
  reg full;
  reg [7:0] data;
  always @(posedge clk) begin
    if (rst) begin
      full <= 1'b0;
      data <= 8'd0;
    end else if (full && ready_i) begin
      full <= 1'b0;
    end else if (!full && valid_i) begin
      data <= data_i;
      full <= 1'b1;
    end
  end
  always @* begin
    ready_o = !full;
    valid_o = full;
    data_o  = data;
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1, valid_i = 0, ready_i = 0;
  reg [7:0] data_i = 0;
  wire ready_o_ref, ready_o_dut, valid_o_ref, valid_o_dut;
  wire [7:0] data_o_ref, data_o_dut;
  integer err = 0, n = 0, i;
  RefModule g(.clk(clk), .rst(rst), .valid_i(valid_i), .ready_i(ready_i),
              .data_i(data_i), .ready_o(ready_o_ref), .valid_o(valid_o_ref),
              .data_o(data_o_ref));
  TopModule  d(.clk(clk), .rst(rst), .valid_i(valid_i), .ready_i(ready_i),
              .data_i(data_i), .ready_o(ready_o_dut), .valid_o(valid_o_dut),
              .data_o(data_o_dut));
  initial begin
    repeat (2) @(posedge clk);
    rst = 0;
    for (i = 0; i < 200; i = i + 1) begin
      @(negedge clk);
      {valid_i, ready_i} = $random;
      data_i = $random;
      @(posedge clk);
      #1;
      if (ready_o_ref !== ready_o_dut) err = err + 1;
      if (valid_o_ref !== valid_o_dut) err = err + 1;
      if (data_o_ref !== data_o_dut) err = err + 1;
      n = n + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
