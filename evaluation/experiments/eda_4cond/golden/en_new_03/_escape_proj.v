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
	parameter ADD = 0;
	parameter SUB = 1;
	parameter AND = 2;
	parameter OR = 3;
	always @(*) begin
		if (_sv2v_0)
			;
		case (op)
			ADD: y = a + b;
			SUB: y = a - b;
			AND: y = a & b;
			OR: y = a | b;
		endcase
	end
	initial _sv2v_0 = 0;
endmodule