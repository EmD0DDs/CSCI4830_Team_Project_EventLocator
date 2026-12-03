from django.shortcuts import render, redirect
from django.contrib.auth import login
from .forms import UserSignupForm, UserLoginForm, ProfileForm
from django.contrib.auth.decorators import login_required
# Create your views here.

def login_signup_view(request):
    login_form = UserLoginForm()
    signup_form = UserSignupForm()
    if request.method == "POST":
        if 'login_submit' in request.POST:
            login_form = UserLoginForm(request, request.POST)
            if login_form.is_valid():
                login(request, login_form.get_user())
                return redirect('home')
        elif 'signup_submit' in request.POST:
            signup_form = UserSignupForm(request.POST)
            if signup_form.is_valid():
                user = signup_form.save()
                login(request, user)
                return redirect('home')
            else:
                print(signup_form.errors)



    return render(request, 'LoginSignup/login_signup.html', {
        'login':login_form,
        'signup':signup_form
    })

@login_required(login_url='login_signup')
def profile_view(request):

    if request.method == "POST":
        form = ProfileForm(request.POST, instance=request.user)
        if form.is_valid():
            form.save()
            return redirect('profile')
    else:
        form = ProfileForm(instance=request.user)

    return render(request, 'Profile/profile.html', {"form": form})