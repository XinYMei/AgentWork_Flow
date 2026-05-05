function out = sample_square_sum(x)
%SAMPLE_SQUARE_SUM Example function for workflow validation.
evens = x(mod(x, 2) == 0);
out = sum(evens .^ 2);
end
