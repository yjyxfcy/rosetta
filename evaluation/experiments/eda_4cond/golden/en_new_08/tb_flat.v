`timescale 1ns/1ps
module RefModule (input clk, input areset, input req, input ack,
                  output reg [3:0] count);
  wire handshake = req & ack;
  always @(posedge clk or posedge areset) begin
    if (areset) count <= 4'd0;
    else if (handshake) count <= count + 4'd1;
  end
endmodule

module tb;
  reg clk = 0;
  always #5 clk = ~clk;
  reg areset = 1;
  reg req = 0, ack = 0;
  wire [3:0] count_ref, count_dut;
  integer err = 0, n = 0;
  RefModule g(.clk(clk), .areset(areset), .req(req), .ack(ack), .count(count_ref));
  TopModule  d(.clk(clk), .areset(areset), .req(req), .ack(ack), .count(count_dut));
  initial begin
    repeat (3) @(posedge clk);
    areset = 0;
    repeat (200) begin
      @(negedge clk);
      // Drive req high most of the time: the assertion is checked by the
      // assertion-enabled oracle, so keep the counter's own coverage rich.
      req = ($random % 4) != 0;
      ack = $random;
      @(posedge clk);
      @(negedge clk);
      n = n + 1;
      if (count_ref !== count_dut) err = err + 1;
    end
    $display("Mismatches: %0d in %0d samples", err, n);
    $finish(err ? 1 : 0);
  end
endmodule
