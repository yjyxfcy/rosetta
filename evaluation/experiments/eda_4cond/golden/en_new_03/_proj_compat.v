module TopModule (
	op,
	a,
	b,
	y
);
	reg _sv2v_0;
	input [1:0] op;
	input [7:0] a;
	input [7:0] b;
	output reg [7:0] y;
	always @(*) begin
		if (_sv2v_0)
			;
		case (op)
			2'd0: y = a + b;
			2'd1: y = a - b;
			2'd2: y = a & b;
			2'd3: y = a | b;
		endcase
	end
	initial _sv2v_0 = 0;
endmodule