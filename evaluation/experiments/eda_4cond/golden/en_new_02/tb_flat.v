`timescale 1ns/1ps
module RefModule (input clk, input rst, input en, output reg [1:0] count);
  parameter ZERO = 0, ONE = 1, TWO = 2;
  reg [1:0] state;
  always @(posedge clk, posedge rst) begin
    if (rst) state <= ZERO;
    else if (en) begin
      case (state)
        ZERO: state <= ONE;
        ONE:  state <= TWO;
        TWO:  state <= ZERO;
      endcase
    end
  end
  always @* begin
    case (state)
      ZERO: count = 2'd0;
      ONE:  count = 2'd1;
      TWO:  count = 2'd2;
    endcase
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg rst = 1, en = 0;
  wire [1:0] count_ref, count_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .rst(rst), .en(en), .count(count_ref));
  TopModule  d(.clk(clk), .rst(rst), .en(en), .count(count_dut));
  initial begin
    repeat (3) @(posedge clk);
    rst = 0;
    repeat (80) begin
      @(negedge clk);
      en = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (count_ref !== count_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
