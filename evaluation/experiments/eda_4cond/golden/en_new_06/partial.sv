module TopModule (
  input clk,
  input [1:0] sel,
  input [3:0] d0,
  input [3:0] d1,
  input [3:0] d2,
  input [3:0] d3,
  input areset,
  output logic [3:0] y
);

  // TODO: select one of d0..d3 combinationally and accumulate it on the clock

endmodule
