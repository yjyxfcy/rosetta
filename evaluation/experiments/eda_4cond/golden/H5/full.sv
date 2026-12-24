module TopModule (
  input logic [7:0] in,
  input logic [2:0] sel,
  output logic [7:0] out
);

  always_comb out = (in >> sel) | (in << (8 - sel));

endmodule
