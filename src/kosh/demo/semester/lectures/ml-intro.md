# Intro to Machine Learning - Seminar Notes

*Guest session by Dr. Harish Nambiar, organized by the coding club, open to all first-years*

## What is machine learning?
Machine learning is the study of algorithms that improve with experience. Instead of writing explicit rules (if this then that), we give the computer examples and let it find the patterns. Machine learning is everywhere: spam filters, recommendation on streaming apps, maps predicting traffic.

Dr. Nambiar's one-line definition: "machine learning is programming with data instead of rules."

## Three main types
1. **Supervised learning**: we have labelled data (input and correct output).
   - Classification: is this email spam or not?
   - Regression: predict the price of a house from its area
2. **Unsupervised learning**: no labels, find structure.
   - Clustering: group similar customers together
3. **Reinforcement learning**: an agent learns by trial and reward, such as game-playing programs.

## The typical workflow
- Collect data
- Clean it (this takes 80% of the time, apparently)
- Split into training and test sets
- Choose a model and train it
- Evaluate on the test set
- Improve, repeat

## Key vocabulary
- **Feature**: an input variable (e.g. area, number of bedrooms)
- **Label**: the thing we want to predict
- **Model**: the function learned from data
- **Overfitting**: model memorises training data and fails on new data
- **Underfitting**: model is too simple to capture the pattern

## Simple example: linear regression
Fit a line y = w x + b by minimising the squared error between predictions and true values. Gradient descent: repeatedly step downhill on the error curve. This is the first model we will build in the club workshop.

## Tools
Python, NumPy, pandas, scikit-learn. Later, PyTorch for deep learning. Everything runs on a normal laptop for small datasets, no GPU needed for the first month.

## Takeaways
- Machine learning needs good data more than fancy models
- Always keep a test set untouched
- Start with the simplest model and see how far it goes

## To-do
- Install Python + scikit-learn before the machine learning workshop
- Try the iris dataset classification at home
- Ask Dr. Nambiar about research internships (he said to email him)
