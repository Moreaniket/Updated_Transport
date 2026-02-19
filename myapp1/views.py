from django.shortcuts import render,redirect,HttpResponse
from datetime import datetime
from .models import customer,Booking
import qrcode
from io import BytesIO
import base64

from django.core.mail import send_mail
from django.conf import settings
import pyotp
from django.core.mail import send_mail
import random
from django.http import JsonResponse
import json

# For Playwright distance calculation
import asyncio
import re
from urllib.parse import quote_plus
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError


# Create your views here.
def home(request):
    return render(request,"index.html")


def about(request):
    return render(request,"about.html")


def contact(request):
    return render(request,"contact.html")

def book(request):
    current_time= datetime.now()
    return render(request,"book.html",{'current_time':current_time})

def register(request):
    return render(request,"register.html")
def login(request):
    return render(request,"login.html")




def save(request):
    if request.method=="POST":
        nm=request.POST["name"]
        em=request.POST["email"]
        nmb=request.POST["number"]
        add=request.POST["address"]
        ct=request.POST["city"]
        st=request.POST["state"]
        pin=request.POST["pincode"]
        ps=request.POST["password"]
        cps=request.POST["confpassword"]

        if ps==cps:

            data=customer(name=nm,email=em,number=nmb,address=add,city=ct,state=st,pincode=pin,password=ps)
            data.save()
            return redirect("/login")
        else:
            return HttpResponse("Password Not Matching")
    else:
        return HttpResponse("Fails...")



def check(request):
    if request.method=="POST":
        em=request.POST["email"]
        ps=request.POST["password"]

        data=customer.objects.filter(email=em,password=ps)
        if data:
            request.session["username"]=em
            request.session["password"]=ps
            return redirect("/dashboard")
        else:
            return HttpResponse("Fails")
    else:
        return redirect("/login")


def dashboard(request):
    if request.session.get('username') is not None:
        user_email = request.session["username"]
        password = request.session["password"]


        data = customer.objects.filter(email=user_email, password=password)
        if data:

            customer_instance = customer.objects.get(email=user_email)

            # Show most recent bookings first
            bookings = Booking.objects.filter(user=customer_instance).order_by('-id')


            latest_booking = bookings.last()
            amount = latest_booking.amount if latest_booking else 0

            return render(request, "dashboard.html", {
                'data': data,
                'bookings': bookings,
                'amount': amount
            })
        else:
            return HttpResponse("User Not Found")
    else:
        return redirect('/')



def logout(request):
    del request.session['username']
    del request.session['password']
    return redirect('/')


async def _get_driving_distance(from_place: str, to_place: str):
    """
    Use Playwright to fetch driving distance (in km) from distance.to.
    Returns a float distance in km, or None if not found.
    """
    from_encoded = quote_plus(from_place)
    to_encoded = quote_plus(to_place)

    url = f"https://www.distance.to/{from_encoded}/{to_encoded}"

    async with async_playwright() as p:
        # Match the working sample as closely as possible
        browser = await p.chromium.launch(headless=False)
        page = await browser.new_page()

        try:
            await page.goto(url, timeout=60000)
        except PlaywrightTimeoutError:
            await browser.close()
            return None

        # Small delay so JS can update the UI
        await page.wait_for_timeout(8000)

        driving_text = None
        try:
            locator = page.locator("text=Driving route")
            await locator.first.wait_for(timeout=10000)
            elements = await locator.all()
            for el in elements:
                full = await el.text_content()
                if full and "Driving route" in full:
                    driving_text = full.strip()
                    break
        except PlaywrightTimeoutError:
            pass

        await browser.close()

        if not driving_text:
            return None

        # Example text: "Driving route: 23.11 mi (37.19 km)"
        # Use the same regex as in your working script to capture "37.19 km"
        match = re.search(r"\(([\d\.]+ km)\)", driving_text)
        if not match:
            return None

        km_value_str = match.group(1)  # e.g. "37.19 km"
        try:
            # Extract numeric part and convert to float
            return float(km_value_str.split()[0])
        except (ValueError, IndexError):
            return None


def get_driving_distance(from_place: str, to_place: str):
    """
    Synchronous wrapper so we can call Playwright from a Django view.
    """
    return asyncio.run(_get_driving_distance(from_place, to_place))


def calculate_amount(goods_type: str, distance_km: float) -> int:
    """
    Calculate total amount based on goods type and distance.
    Rate Card:
      Furniture: ₹40/km
      Electronics: ₹50/km
      Perishable Goods: ₹60/km
      Construction Materials: ₹45/km
      General Rental: ₹25/km
    """
    goods_type = (goods_type or "").lower()
    rates = {
        "furniture": 40,
        "electronics": 50,
        "perishable": 60,   # "Perishable Goods"
        "construction": 45, # "Construction Materials"
        "general": 25,      # "General Rental"
    }
    rate_per_km = rates.get(goods_type, 40)  # default to 40 if unknown
    return int(distance_km * rate_per_km)


def savebook(request):
    if request.method == 'POST':
        pk = request.POST['pickup']
        de = request.POST['delivery']
        gt = request.POST['goodtype']
        vt = request.POST['vehicletype']
        pd = request.POST['date']
        dt_str = request.POST.get('distance')
        am_str = request.POST.get('amount')

        # Get the logged-in user's email from the session
        user_email = request.session.get("username")
        if not user_email:
            return redirect('/login')

        # Get the customer instance
        customer_instance = customer.objects.get(email=user_email)

        # If distance and amount are already calculated on the frontend, use them.
        # Otherwise, calculate them here using Playwright and the rate card.
        distance_km = None
        amount = None

        if dt_str and am_str:
            try:
                distance_km = float(dt_str)
                amount = int(float(am_str))
            except ValueError:
                distance_km = None
                amount = None

        if distance_km is None or amount is None:
            # 1) Get driving distance using Playwright
            distance_km = get_driving_distance(pk, de)
            if distance_km is None:
                return HttpResponse(
                    "<script>alert('Could not calculate driving distance. Please try again.');"
                    "window.location.href='/book';</script>"
                )

            # 2) Calculate amount using the rate card
            amount = calculate_amount(gt, distance_km)

        # 3) Create a booking and save it
        data = Booking(
            pickup=pk,
            delivery=de,
            goodtype=gt,
            vehicletype=vt,
            pickupdate=pd,
            distance=round(distance_km, 2),
            amount=amount,
            user=customer_instance
        )
        data.save()

        # 4) Send confirmation email
        subject = "Booking Confirmation"
        message = (
            f"Dear {customer_instance.name},\n\n"
            f"Your booking has been confirmed successfully! Here are the details:\n"
            f"Pickup Location: {pk}\n"
            f"Delivery Location: {de}\n"
            f"Good Type: {gt}\n"
            f"Vehicle Type: {vt}\n"
            f"Pickup Date: {pd}\n"
            f"Distance: {round(distance_km, 2)} km\n"
            f"Amount: ₹{amount}\n\n"
            f"Thank you for choosing our service!"
        )
        from_email = settings.EMAIL_HOST_USER
        recipient_list = [user_email]

        send_mail(subject, message, from_email, recipient_list)

        return redirect('/dashboard')
    else:
        return HttpResponse("Request method not allowed.")


def calculate_distance(request):
    """
    AJAX endpoint: given pickup, delivery, goodtype, returns distance_km and amount.
    Uses the same Playwright + rate card logic as savebook.
    """
    if request.method != 'POST':
        return JsonResponse({"success": False, "error": "Invalid request method"}, status=405)

    try:
        payload = json.loads(request.body.decode('utf-8'))
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON data"}, status=400)

    pk = (payload.get('pickup') or "").strip()
    de = (payload.get('delivery') or "").strip()
    gt = (payload.get('goodtype') or "").strip()

    if not pk or not de:
        return JsonResponse({"success": False, "error": "Pickup and Delivery are required"}, status=400)

    distance_km = get_driving_distance(pk, de)
    if distance_km is None:
        return JsonResponse({"success": False, "error": "Could not calculate driving distance"}, status=500)

    amount = calculate_amount(gt, distance_km)

    return JsonResponse({
        "success": True,
        "distance_km": round(distance_km, 2),
        "amount": amount,
    })




def payment(request):
    qr_code = None
    upi_id = "9834460866-2@ibl"  # Default UPI ID

    # Prefer booking_id so amount always matches the saved booking
    booking_id = request.GET.get('booking_id')
    amount = 0
    if booking_id:
        try:
            booking = Booking.objects.get(id=booking_id)
            amount = booking.amount
        except Booking.DoesNotExist:
            # Fallback to explicit amount if booking not found
            amount = request.GET.get('amount', 0)
    else:
        amount = request.GET.get('amount', 0)

    if request.method == 'POST':
        payment_mode = request.POST.get('payment_mode')

        # Define payment URLs
        payment_urls = {
            'google_pay': f'upi://pay?pa={upi_id}&pn=Recipient%20Name&mc=1234&am={amount}',
            'phonepe': f'upi://pay?pa={upi_id}&pn=Recipient%20Name&mc=1234&am={amount}',
            'paytm': f'upi://pay?pa={upi_id}&pn=Recipient%20Name&mc=1234&am={amount}',
        }


        payment_url = payment_urls.get(payment_mode)
        if payment_url:
            qr = qrcode.make(payment_url)
            buffer = BytesIO()
            qr.save(buffer)
            buffer.seek(0)
            image_png = buffer.getvalue()
            qr_code = base64.b64encode(image_png).decode('utf-8')
            buffer.close()

    return render(request, 'payment.html', {'qr_code': qr_code, 'amount': amount})



def editprofile(request):
    x=request.GET["id"]
    data=customer.objects.filter(id=x)
    return render(request,"editprofile.html",{'data':data})

def saveeditprofile(request):
    if request.method=="POST":
        id=request.POST["id"]
        nm=request.POST["name"]
        em=request.POST["email"]
        nmb=request.POST["number"]
        add=request.POST["address"]
        ct=request.POST["city"]
        st=request.POST["state"]
        pin=request.POST["pincode"]
        ps=request.POST["password"]

        customer.objects.filter(id=id).update(name=nm,email=em,number=nmb,address=add,city=ct,state=st,pincode=pin,password=ps)
        return redirect("/dashboard")
    else:
        return redirect("/editprofile")

def forget(request):
    return render(request,"forget.html")


def reset_password(request):
    return render(request,"reset_password.html")








def send_otp(request):
    if request.method == "POST":
        email = request.POST["email"]
        user = customer.objects.filter(email=email).first()

        if user:
            otp = random.randint(100000, 999999)  # Generate 6-digit OTP
            request.session['reset_email'] = email
            request.session['otp'] = otp  # Store OTP in session


            subject = "Password Reset OTP"
            message = f"Your OTP for password reset is: {otp}"
            from_email = settings.EMAIL_HOST_USER
            send_mail(subject, message, from_email, [email])

            return HttpResponse(
                "<script>alert('OTP sent! Check your email.'); window.location.href='/verify_otp';</script>")
        else:
            return HttpResponse("<script>alert('Email not found!'); window.location.href='/forget';</script>")

    return render(request, 'forget_password.html')



def verify_otp(request):
    if request.method == "POST":
        entered_otp = request.POST["otp"]
        saved_otp = request.session.get('otp')

        if str(entered_otp) == str(saved_otp):
            request.session['otp_verified'] = True
            return redirect('/reset_password')
        else:
            return HttpResponse(
                "<script>alert('Invalid OTP! Try again.'); window.location.href='/verify_otp';</script>")

    return render(request, 'verify_otp.html')



def reset_password(request):
    if request.method == "POST":
        if not request.session.get('otp_verified'):
            return HttpResponse("<script>alert('OTP not verified!'); window.location.href='/forget';</script>")

        email = request.session.get('reset_email')
        new_password = request.POST["new_password"]

        user = customer.objects.filter(email=email).first()
        if user:
            user.password = new_password
            user.save()


            request.session.flush()

            return HttpResponse(
                "<script>alert('Password Reset Successfully! Redirecting to login...'); window.location.href='/login';</script>")
        else:
            return HttpResponse("<script>alert('User not found!'); window.location.href='/forget';</script>")

    return render(request, 'reset_password.html')
























