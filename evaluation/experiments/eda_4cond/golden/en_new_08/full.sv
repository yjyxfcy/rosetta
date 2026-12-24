module TopModule (
  input logic clk,
  input logic areset,
  input logic req,
  input logic ack,
  output logic [3:0] count
);

  property p_ack_needs_req;
    @(posedge clk) ack |-> req;
  endproperty

  ap_ack_needs_req: assert property (p_ack_needs_req);

  wire handshake = req & ack;

  always_ff @(posedge clk or posedge areset) begin
    if (areset) count <= 4'd0;
    else if (handshake) count <= count + 4'd1;
  end

endmodule
