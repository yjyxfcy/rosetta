module TopModule #(
    parameter WIDTH = 4,
    parameter STEP  = 1
) (
    input logic clk,
    input logic rst,
    output logic [WIDTH-1:0] q
);

    generate
        if (WIDTH > 1) begin : gq
            always_ff @(posedge clk)
                if (rst) q <= '0;
                else q <= q + STEP;
        end
    endgenerate

endmodule
