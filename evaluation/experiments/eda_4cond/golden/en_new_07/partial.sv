module TopModule (
  input clk,
  input [7:0] addr,
  input areset,
  output logic valid,
  output logic [3:0] hits
);

  // TODO: flag addresses in the 0x10/0x11, 0x20-0x2F and 0x80-0x8F windows,
  // and count how many sampled addresses have hit one

endmodule
