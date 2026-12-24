module TopModule (
  input clk,
  input areset,
  input req,
  input ack,
  output logic [3:0] count
);

  wire handshake = req & ack;

  always_ff @(posedge clk or posedge areset) begin
    if (areset) count <= 4'd0;
    else if (handshake) count <= count + 4'd1;
  end

endmodule