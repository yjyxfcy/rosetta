module TopModule (
	a,
	b,
	sel_b1,
	sel_b2,
	out_assign,
	out_always
);
	reg _sv2v_0;
	input wire a;
	input wire b;
	input wire sel_b1;
	input wire sel_b2;
	output wire out_assign;
	output reg out_always;
	assign out_assign = (sel_b1 & sel_b2 ? b : a);
	always @(*) begin
		if (_sv2v_0)
			;
		out_always = (sel_b1 & sel_b2 ? b : a);
	end
	initial _sv2v_0 = 0;
endmodule