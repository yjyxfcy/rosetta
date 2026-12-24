module TopModule (
  input clk,
  input [7:0] addr,
  input areset,
  output logic valid,
  output logic [3:0] hits
);

  wire hit = (addr == 8'h10) | (addr == 8'h11) |
             ((addr >= 8'h20) & (addr <= 8'h2F)) |
             ((addr >= 8'h80) & (addr <= 8'h8F));

  always_ff @(posedge clk or posedge areset) begin
    if (areset) begin
      valid <= 1'b0;
      hits  <= 4'd0;
    end else begin
      valid <= hit;
      if (hit) hits <= hits + 4'd1;
    end
  end

endmodule