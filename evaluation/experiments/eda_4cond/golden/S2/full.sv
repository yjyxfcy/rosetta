module TopModule (
  input logic a,
  input logic b,
  input logic sel_b1,
  input logic sel_b2,
  output logic out_assign,
  output logic out_always
);

  assign out_assign = (sel_b1 & sel_b2) ? b : a;
  always_comb out_always = (sel_b1 & sel_b2) ? b : a;

endmodule
