module TopModule (
  input clk,
  input areset,
  input req,
  input ack,
  output logic [3:0] count
);

  // TODO: count cycles where req and ack are both high, and add the
  // concurrent assertion that ack implies req

endmodule
