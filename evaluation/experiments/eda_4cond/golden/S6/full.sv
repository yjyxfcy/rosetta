module TopModule (
  input logic clk,
  input logic load,
  input logic [511:0] data,
  output logic [511:0] q
);

  always_ff @(posedge clk) begin
    if (load) q <= data;
    else q <= q[$bits(q)-1:1] ^ {q[$bits(q)-2:0], 1'b0};
  end

endmodule
