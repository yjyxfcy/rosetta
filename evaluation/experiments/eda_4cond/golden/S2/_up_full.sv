module TopModule (
	a,
	b,
	sel_b1,
	sel_b2,
	out_assign,
	out_always
);
	logic _sv2v_0;
	input logic a;
	input logic b;
	input logic sel_b1;
	input logic sel_b2;
	output logic out_assign;
	output logic out_always;
	assign out_assign = (sel_b1 & sel_b2 ? b : a);
	always_comb begin
		if (_sv2v_0)
			;
		out_always = (sel_b1 & sel_b2 ? b : a);
	end
	initial _sv2v_0 = 0;
endmodule