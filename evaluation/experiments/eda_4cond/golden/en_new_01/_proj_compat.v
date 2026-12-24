module TopModule (
	clk,
	in,
	areset,
	out
);
	reg _sv2v_0;
	input clk;
	input in;
	input areset;
	output wire out;
	reg [1:0] state;
	reg [1:0] next;
	always @(*) begin
		if (_sv2v_0)
			;
		case (state)
			2'd0: next = (in ? 2'd1 : 2'd0);
			2'd1: next = (in ? 2'd2 : 2'd0);
			2'd2: next = (in ? 2'd2 : 2'd3);
			2'd3: next = (in ? 2'd1 : 2'd0);
		endcase
	end
	always @(posedge clk or posedge areset)
		if (areset)
			state <= 2'd0;
		else
			state <= next;
	assign out = state == 2'd3;
	initial _sv2v_0 = 0;
endmodule